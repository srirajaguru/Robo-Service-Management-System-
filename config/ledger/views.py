import csv
import os
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path
from django.conf import settings
from django.shortcuts import render, get_object_or_404, redirect
from django.http import HttpResponse
from django.contrib import messages
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.db.models import Sum, Q, Count
from django.core.paginator import Paginator
from accounts.decorators import staff_required, admin_required
from services.models import Service
from .models import Expense, Payment, LedgerEntry, Invoice
from .forms import ExpenseForm, PaymentForm, InvoiceForm
from notification.services.whatsapp import send_whatsapp_notification, payment_message, invoice_message, generate_whatsapp_web_url


def _redirect_to_service_tab(service_id, tab='expenses'):
    url = reverse('service_detail', kwargs={'pk': service_id})
    return redirect(f"{url}?tab={tab}")


def _compute_invoice_totals(service, other_charges=Decimal('0.00')):
    labor_base = service.service_charge if service.service_charge is not None and service.service_charge > Decimal('0.00') else Decimal('0.00')
    labor_expenses = service.labor_expenses_total
    parts_only = service.parts_expenses_total
    labor_total = labor_base + labor_expenses
    other = other_charges if other_charges is not None and other_charges > Decimal('0.00') else Decimal('0.00')
    discount = service.discount if service.discount is not None and service.discount > Decimal('0.00') else Decimal('0.00')
    subtotal = labor_total + parts_only + other
    total = max(Decimal('0.00'), subtotal - discount)
    paid = service.total_paid
    balance = max(Decimal('0.00'), total - paid)
    return {
        'labor_base': labor_base,
        'labor_expenses': labor_expenses,
        'labor_total': labor_total,
        'parts_only': parts_only,
        'other': other,
        'discount': discount,
        'subtotal': subtotal,
        'total': total,
        'paid': paid,
        'balance': balance,
    }


def _sync_invoice(service, staff_profile=None, create_if_missing=False):
    """Synchronize Invoice amounts with current service charges, expenses, and payments."""
    invoice = getattr(service, 'invoice', None)
    if not invoice and not create_if_missing:
        return None

    other = invoice.other_charges if invoice else Decimal('0.00')
    totals = _compute_invoice_totals(service, other_charges=other)

    if not invoice:
        invoice = Invoice.objects.create(
            service=service,
            labor_charge=totals['labor_total'],
            parts_charge=totals['parts_only'],
            other_charges=totals['other'],
            discount=totals['discount'],
            sub_total_amount=totals['subtotal'],
            total_amount=totals['total'],
            paid_amount=totals['paid'],
            balance_amount=totals['balance'],
            created_by=staff_profile,
        )
        LedgerEntry.objects.create(
            service=service,
            action='Invoice Generated',
            description=f"Generated Invoice {invoice.invoice_number} (Total: ₹{totals['total']})",
            amount=totals['total'],
            created_by=staff_profile,
        )
        return invoice

    invoice.labor_charge = totals['labor_total']
    invoice.parts_charge = totals['parts_only']
    invoice.discount = totals['discount']
    invoice.sub_total_amount = totals['subtotal']
    invoice.total_amount = totals['total']
    invoice.paid_amount = totals['paid']
    invoice.balance_amount = totals['balance']
    invoice.save()
    return invoice


def _get_shop_payment_info():
    return {
        'upi_id': getattr(settings, 'SHOP_UPI_ID', ''),
        'upi_phone': getattr(settings, 'SHOP_UPI_PHONE', '8122227042'),
        'bank_name': getattr(settings, 'SHOP_BANK_NAME', ''),
        'bank_account': getattr(settings, 'SHOP_BANK_ACCOUNT', ''),
        'bank_ifsc': getattr(settings, 'SHOP_BANK_IFSC', ''),
    }


def _find_browser_executable():
    """Find Microsoft Edge or Google Chrome for headless HTML-to-PDF rendering."""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _render_html_to_pdf_bytes(html_content: str):
    """Convert rendered HTML into PDF bytes using headless Edge/Chrome if available."""
    browser = _find_browser_executable()
    if not browser:
        return None

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        html_file = tmp_path / "invoice.html"
        pdf_file = tmp_path / "invoice.pdf"
        user_data_dir = tmp_path / "profile"
        html_file.write_text(html_content, encoding="utf-8")

        cmd = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--no-pdf-header-footer",
            f"--user-data-dir={user_data_dir}",
            f"--print-to-pdf={pdf_file}",
            html_file.as_uri(),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=25)
            if proc.returncode == 0 and pdf_file.exists() and pdf_file.stat().st_size > 0:
                return pdf_file.read_bytes()
        except (OSError, subprocess.SubprocessError):
            return None
    return None


@admin_required
def ledger_list(request):
    entries_qs = LedgerEntry.objects.select_related('service', 'service__customer', 'created_by').all().order_by('-created_at')
    
    action_filter = request.GET.get('action')
    if action_filter:
        entries_qs = entries_qs.filter(action=action_filter)
        
    query = request.GET.get('q', '').strip()
    if query:
        entries_qs = entries_qs.filter(
            Q(description__icontains=query) |
            Q(service__service_id__icontains=query) |
            Q(service__customer__name__icontains=query) |
            Q(service__customer__phone_number__icontains=query)
        )
        
    paginator = Paginator(entries_qs, 30)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    # Compute high-level financial summary
    all_services = Service.objects.all()
    total_revenue = sum((s.total_amount for s in all_services), Decimal('0.00'))
    total_expenses = Expense.objects.exclude(expense_type='Labor').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    total_collected = Payment.objects.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    total_outstanding = max(Decimal('0.00'), total_revenue - total_collected)
    net_margin = total_revenue - total_expenses
    
    return render(request, 'ledger/list.html', {
        'entries': page_obj,
        'page_obj': page_obj,
        'action_choices': LedgerEntry.ACTION_CHOICES,
        'action_filter': action_filter,
        'selected_action': action_filter,
        'query': query,
        'total_revenue': total_revenue,
        'total_expenses': total_expenses,
        'total_collected': total_collected,
        'total_outstanding': total_outstanding,
        'net_margin': net_margin,
        'total_entries': entries_qs.count()
    })


@staff_required
def expense_create(request, service_id):
    service = get_object_or_404(Service, pk=service_id)
    if request.method == 'POST':
        form = ExpenseForm(request.POST)
        if form.is_valid():
            expense = form.save(commit=False)
            expense.service = service
            expense.created_by = getattr(request.user, 'staffprofile', None)
            expense.save()

            LedgerEntry.objects.create(
                service=service,
                action='Expense Added',
                description=f"Added {expense.expense_type}: {expense.description} (₹{expense.amount})",
                amount=expense.amount,
                created_by=expense.created_by
            )
            _sync_invoice(service)
            messages.success(request, f"Expense '{expense.description}' of ₹{expense.amount} added to service {service.service_id}.")
        else:
            for field_errors in form.errors.values():
                for err in field_errors:
                    messages.error(request, err)
    return _redirect_to_service_tab(service.pk, 'expenses')


@staff_required
def expense_edit(request, expense_id):
    expense = get_object_or_404(Expense, pk=expense_id)
    service = expense.service
    if request.method == 'POST':
        old_type = expense.expense_type
        old_desc = expense.description
        old_amount = expense.amount
        form = ExpenseForm(request.POST, instance=expense)
        if form.is_valid():
            updated = form.save()
            staff = getattr(request.user, 'staffprofile', None)
            LedgerEntry.objects.create(
                service=service,
                action='Expense Added',
                description=f"Updated {old_type} '{old_desc}' (₹{old_amount}) ➔ {updated.expense_type} '{updated.description}' (₹{updated.amount})",
                amount=updated.amount,
                created_by=staff
            )
            _sync_invoice(service)
            messages.success(request, f"Expense '{updated.description}' updated to ₹{updated.amount}.")
        else:
            for field_errors in form.errors.values():
                for err in field_errors:
                    messages.error(request, err)
    return _redirect_to_service_tab(service.pk, 'expenses')


@staff_required
def expense_delete(request, expense_id):
    expense = get_object_or_404(Expense, pk=expense_id)
    service = expense.service
    if request.method == 'POST':
        amount = expense.amount
        desc = expense.description
        expense.delete()

        LedgerEntry.objects.create(
            service=service,
            action='Expense Added',
            description=f"Removed Expense: {desc} (-₹{amount})",
            amount=amount,
            created_by=getattr(request.user, 'staffprofile', None)
        )
        _sync_invoice(service)
        messages.success(request, f"Expense '{desc}' removed.")
    return _redirect_to_service_tab(service.pk, 'expenses')


@staff_required
def payment_create(request, service_id):
    service = get_object_or_404(Service, pk=service_id)
    if request.method == 'POST':
        form = PaymentForm(request.POST)
        if form.is_valid():
            payment = form.save(commit=False)
            payment.service = service
            payment.received_by = getattr(request.user, 'staffprofile', None)
            payment.save()

            LedgerEntry.objects.create(
                service=service,
                action='Payment Received',
                description=f"Payment received: ₹{payment.amount} via {payment.payment_method}" + (f" (Ref: {payment.reference_number})" if payment.reference_number else ""),
                amount=payment.amount,
                created_by=payment.received_by
            )
            _sync_invoice(service)

            if request.POST.get('send_whatsapp') == '1':
                send_whatsapp_notification(
                    service=service,
                    notification_type='Payment',
                    message=payment_message(service, payment),
                    staff_profile=payment.received_by
                )

            messages.success(request, f"Payment of ₹{payment.amount} recorded. Balance: ₹{service.balance_amount}")

    return _redirect_to_service_tab(service.pk, 'payments')


@staff_required
def invoice_view(request, service_id):
    service = get_object_or_404(Service.objects.select_related('customer', 'created_by'), pk=service_id)

    if service.status not in ['Completed', 'Delivered']:
        messages.warning(request, "Invoices can only be generated after the service is marked Completed or Delivered.")
        return redirect('service_detail', pk=service.pk)

    staff = getattr(request.user, 'staffprofile', None)
    invoice = _sync_invoice(service, staff_profile=staff, create_if_missing=True)

    page_size = request.GET.get('size', 'a4').lower()
    if page_size not in ('a4', 'a5'):
        page_size = 'a4'

    if request.method == 'POST':
        notes = (request.POST.get('notes') or '').strip()
        invoice.notes = notes
        invoice.save(update_fields=['notes'])
        messages.success(request, "Invoice notes updated.")
        return redirect(f"{reverse('invoice_view', args=[service.pk])}?size={page_size}")

    totals = _compute_invoice_totals(service, other_charges=invoice.other_charges)
    inv_msg = invoice_message(service, invoice)
    whatsapp_invoice_url = generate_whatsapp_web_url(
        service.customer.phone_number if service.customer else '',
        inv_msg
    )

    return render(request, 'ledger/invoice.html', {
        'service': service,
        'invoice': invoice,
        'customer': service.customer,
        'expenses': service.expenses.order_by('created_at', 'id'),
        'payments': service.payments.all(),
        'totals': totals,
        'shop_payment': _get_shop_payment_info(),
        'page_size': page_size,
        'whatsapp_invoice_url': whatsapp_invoice_url,
        'now': timezone.now(),
    })


@staff_required
def invoice_pdf(request, service_id):
    service = get_object_or_404(Service.objects.select_related('customer', 'created_by'), pk=service_id)

    if service.status not in ['Completed', 'Delivered']:
        messages.warning(request, "PDF Invoices can only be generated after the service is marked Completed or Delivered.")
        return redirect('service_detail', pk=service.pk)

    staff = getattr(request.user, 'staffprofile', None)
    invoice = _sync_invoice(service, staff_profile=staff, create_if_missing=True)
    totals = _compute_invoice_totals(service, other_charges=invoice.other_charges)

    page_size = request.GET.get('size', 'a4').lower()
    if page_size not in ('a4', 'a5'):
        page_size = 'a4'

    context = {
        'service': service,
        'invoice': invoice,
        'customer': service.customer,
        'expenses': service.expenses.order_by('created_at', 'id'),
        'payments': service.payments.all(),
        'totals': totals,
        'shop_payment': _get_shop_payment_info(),
        'page_size': page_size,
        'now': timezone.now(),
        'auto_print': False,
    }
    html_content = render_to_string('ledger/invoice_pdf.html', context)

    pdf_bytes = _render_html_to_pdf_bytes(html_content)
    filename = f"{invoice.invoice_number}_{service.service_id}_{page_size.upper()}.pdf"
    if pdf_bytes:
        disposition = "inline" if request.GET.get('inline') == '1' else "attachment"
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
        return response

    context['auto_print'] = True
    return render(request, 'ledger/invoice_pdf.html', context)


@admin_required
def reports_monthly(request):
    current_year = timezone.now().year
    current_month = timezone.now().month

    year = int(request.GET.get('year', current_year))
    month = int(request.GET.get('month', current_month))

    services_qs = Service.objects.filter(
        created_at__year=year,
        created_at__month=month
    ).select_related('customer', 'created_by').order_by('-created_at')

    total_services = services_qs.count()
    completed_count = services_qs.filter(status__in=['Completed', 'Delivered']).count()
    total_billed = sum((s.total_amount for s in services_qs), Decimal('0.00'))
    total_parts = sum((s.parts_expenses_total for s in services_qs), Decimal('0.00'))
    total_collected = sum((s.total_paid for s in services_qs), Decimal('0.00'))
    total_outstanding = sum((s.balance_amount for s in services_qs), Decimal('0.00'))
    net_profit = total_billed - total_parts

    months_list = [
        (1, 'January'), (2, 'February'), (3, 'March'), (4, 'April'),
        (5, 'May'), (6, 'June'), (7, 'July'), (8, 'August'),
        (9, 'September'), (10, 'October'), (11, 'November'), (12, 'December')
    ]
    years_list = range(current_year - 3, current_year + 2)

    return render(request, 'reports/monthly.html', {
        'services': services_qs,
        'year': year,
        'month': month,
        'month_name': dict(months_list).get(month, ''),
        'total_services': total_services,
        'completed_count': completed_count,
        'total_billed': total_billed,
        'total_parts': total_parts,
        'total_collected': total_collected,
        'total_outstanding': total_outstanding,
        'net_profit': net_profit,
        'months_list': months_list,
        'years_list': years_list,
    })


@admin_required
def export_monthly_csv(request):
    year = int(request.GET.get('year', timezone.now().year))
    month = int(request.GET.get('month', timezone.now().month))

    services_qs = Service.objects.filter(
        created_at__year=year,
        created_at__month=month
    ).select_related('customer', 'created_by').order_by('created_at')

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="ROBO_DIGITAL_Report_{year}_{month:02d}.csv"'

    writer = csv.writer(response)
    writer.writerow([
        'Service ID', 'Customer Name', 'Phone', 'Device', 'Brand/Model',
        'Service Date', 'Completion Date', 'Status', 'Staff', 'Labor Charge',
        'Parts Expense', 'Total Billed', 'Total Paid', 'Balance'
    ])

    for s in services_qs:
        writer.writerow([
            s.service_id,
            s.customer.name,
            s.customer.phone_number,
            s.device_type,
            f"{s.brand} {s.model}",
            s.created_at.strftime('%d-%b-%Y'),
            s.completed_at.strftime('%d-%b-%Y') if s.completed_at else '-',
            s.status,
            s.created_by.name if s.created_by else '-',
            f"{s.total_labor_amount:.2f}",
            f"{s.parts_expenses_total:.2f}",
            f"{s.total_amount:.2f}",
            f"{s.total_paid:.2f}",
            f"{s.balance_amount:.2f}",
        ])

    return response


@admin_required
def reports_yearly(request):
    current_year = timezone.now().year
    year = int(request.GET.get('year', current_year))

    monthly_data = []
    total_yearly_services = 0
    total_yearly_revenue = Decimal('0.00')
    total_yearly_expenses = Decimal('0.00')
    total_yearly_collected = Decimal('0.00')

    month_names = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
    for m in range(1, 13):
        m_services = Service.objects.filter(created_at__year=year, created_at__month=m)
        count = m_services.count()
        revenue = sum((s.total_amount for s in m_services), Decimal('0.00'))
        expenses = sum((s.parts_expenses_total for s in m_services), Decimal('0.00'))
        collected = sum((s.total_paid for s in m_services), Decimal('0.00'))
        profit = revenue - expenses

        total_yearly_services += count
        total_yearly_revenue += revenue
        total_yearly_expenses += expenses
        total_yearly_collected += collected

        monthly_data.append({
            'month_num': m,
            'month_name': month_names[m - 1],
            'count': count,
            'revenue': revenue,
            'expenses': expenses,
            'collected': collected,
            'profit': profit,
        })

    years_list = range(current_year - 4, current_year + 2)

    return render(request, 'reports/yearly.html', {
        'year': year,
        'monthly_data': monthly_data,
        'total_yearly_services': total_yearly_services,
        'total_yearly_revenue': total_yearly_revenue,
        'total_yearly_expenses': total_yearly_expenses,
        'total_yearly_collected': total_yearly_collected,
        'total_yearly_profit': total_yearly_revenue - total_yearly_expenses,
        'years_list': years_list,
    })


@admin_required
def export_yearly_csv(request):
    year = int(request.GET.get('year', timezone.now().year))
    month_names = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="ROBO_DIGITAL_Yearly_Summary_{year}.csv"'

    writer = csv.writer(response)
    writer.writerow(['Month', 'Total Services', 'Revenue (₹)', 'Expenses (₹)', 'Net Margin (₹)', 'Collected (₹)'])

    for m in range(1, 13):
        m_services = Service.objects.filter(created_at__year=year, created_at__month=m)
        count = m_services.count()
        revenue = sum((s.total_amount for s in m_services), Decimal('0.00'))
        expenses = sum((s.parts_expenses_total for s in m_services), Decimal('0.00'))
        collected = sum((s.total_paid for s in m_services), Decimal('0.00'))
        profit = revenue - expenses

        writer.writerow([
            month_names[m - 1],
            count,
            f"{revenue:.2f}",
            f"{expenses:.2f}",
            f"{profit:.2f}",
            f"{collected:.2f}"
        ])

    return response
