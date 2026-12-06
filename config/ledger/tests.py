from decimal import Decimal
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import StaffProfile
from customers.models import Customer
from services.models import Service
from .models import Expense, Invoice, Payment


class FullWebsiteAndInvoiceTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(username="admin1", password="secret")
        self.admin_staff = StaffProfile.objects.create(
            user=self.admin_user,
            name="Admin User",
            role="Admin",
            is_active=True,
        )
        self.staff_user = User.objects.create_user(username="tech1", password="secret")
        self.staff_profile = StaffProfile.objects.create(
            user=self.staff_user,
            name="Tech Ravi",
            role="Staff",
            is_active=True,
        )
        self.customer = Customer.objects.create(
            name="Arun Kumar",
            phone_number="9876543210",
            address="Musiri",
        )
        self.service = Service.objects.create(
            customer=self.customer,
            device_type="Laptop",
            brand="Dell",
            model="Inspiron 15",
            complaint="No power",
            initial_diagnosis="Short on 19V rail",
            status="Completed",
            service_charge=Decimal("500.00"),
            discount=Decimal("100.00"),
            created_by=self.staff_profile,
        )

    def test_parts_expenses_labor_and_exact_invoice_calculations(self):
        self.client.force_login(self.staff_user)

        # Add Labor expense + Spare Part expense via Parts & Expenses tab
        self.client.post(reverse("expense_create", args=[self.service.pk]), {
            "expense_type": "Labor",
            "description": "IC Reballing Labor",
            "amount": "300.00",
        })
        self.client.post(reverse("expense_create", args=[self.service.pk]), {
            "expense_type": "Spare Part",
            "description": "Charging IC",
            "amount": "450.00",
        })

        # Edit spare part expense
        part = self.service.expenses.get(expense_type="Spare Part")
        self.client.post(reverse("expense_edit", args=[part.pk]), {
            "expense_type": "Motherboard Chip",
            "description": "Original Charging IC",
            "amount": "550.00",
        })

        # Record partial payment
        self.client.post(reverse("payment_create", args=[self.service.pk]), {
            "amount": "600.00",
            "payment_method": "UPI",
            "reference_number": "UPI123456",
        })

        # Verify Service calculation properties:
        # Base labor 500 + Labor expense 300 = 800 total labor
        # Non-labor parts = 550
        # Subtotal = 1350, Discount = 100 -> Grand Total = 1250
        # Paid = 600 -> Balance Due = 650
        self.service.refresh_from_db()
        self.assertEqual(self.service.labor_expenses_total, Decimal("300.00"))
        self.assertEqual(self.service.total_labor_amount, Decimal("800.00"))
        self.assertEqual(self.service.parts_expenses_total, Decimal("550.00"))
        self.assertEqual(self.service.subtotal_amount, Decimal("1350.00"))
        self.assertEqual(self.service.total_amount, Decimal("1250.00"))
        self.assertEqual(self.service.total_paid, Decimal("600.00"))
        self.assertEqual(self.service.balance_amount, Decimal("650.00"))
        self.assertEqual(self.service.payment_status, "Partially Paid")

        # Verify service_detail has no separate labor block, and shows exact split totals
        detail_resp = self.client.get(f"{reverse('service_detail', args=[self.service.pk])}?tab=expenses")
        self.assertEqual(detail_resp.status_code, 200)
        self.assertNotContains(detail_resp, "laborChargeCard")
        self.assertNotContains(detail_resp, "Update Labor Charge")
        self.assertContains(detail_resp, "₹800.00")
        self.assertContains(detail_resp, "₹550.00")
        self.assertContains(detail_resp, "₹1250.00")
        self.assertContains(detail_resp, "₹650.00")

        # Verify Invoice sync & math
        inv_resp = self.client.get(reverse("invoice_view", args=[self.service.pk]))
        self.assertEqual(inv_resp.status_code, 200)
        invoice = Invoice.objects.get(service=self.service)
        self.assertEqual(invoice.labor_charge, Decimal("800.00"))
        self.assertEqual(invoice.parts_charge, Decimal("550.00"))
        self.assertEqual(invoice.sub_total_amount, Decimal("1350.00"))
        self.assertEqual(invoice.discount, Decimal("100.00"))
        self.assertEqual(invoice.total_amount, Decimal("1250.00"))
        self.assertEqual(invoice.paid_amount, Decimal("600.00"))
        self.assertEqual(invoice.balance_amount, Decimal("650.00"))

        # Verify main descriptions only (NO sub-descriptions)
        self.assertContains(inv_resp, "Laptop Service &amp; Labor Charge")
        self.assertContains(inv_resp, "IC Reballing Labor")
        self.assertContains(inv_resp, "Original Charging IC")
        self.assertNotContains(inv_resp, "Service Expense / Spare Component")
        self.assertNotContains(inv_resp, "Technician Labor Work")
        self.assertNotContains(inv_resp, "Work / Diagnosis:")
        self.assertNotContains(inv_resp, "Replacement Part / Consumable")

        # Verify POST delete updates Invoice totals cleanly
        self.client.post(reverse("expense_delete", args=[part.pk]))
        invoice.refresh_from_db()
        self.assertEqual(invoice.parts_charge, Decimal("0.00"))
        self.assertEqual(invoice.sub_total_amount, Decimal("800.00"))
        self.assertEqual(invoice.total_amount, Decimal("700.00"))
        self.assertEqual(invoice.balance_amount, Decimal("100.00"))

    @override_settings(SHOP_UPI_ID="robodigital@upi", SHOP_UPI_PHONE="8122227042")
    def test_invoice_pdf_a4_and_a5_main_description_only(self):
        self.client.force_login(self.staff_user)
        Expense.objects.create(
            service=self.service,
            expense_type="Labor",
            description="Chip Level Repair",
            amount=Decimal("250.00"),
            created_by=self.staff_profile,
        )

        for size in ("a4", "a5"):
            inv_resp = self.client.get(f"{reverse('invoice_view', args=[self.service.pk])}?size={size}")
            self.assertEqual(inv_resp.status_code, 200)
            self.assertNotContains(inv_resp, "Customer Signature")
            self.assertContains(inv_resp, "Authorized Signatory")

            pdf_resp = self.client.get(f"{reverse('invoice_pdf', args=[self.service.pk])}?size={size}")
            self.assertEqual(pdf_resp.status_code, 200)
            if pdf_resp["Content-Type"] == "application/pdf":
                self.assertTrue(pdf_resp.content.startswith(b"%PDF-"))
            else:
                self.assertContains(pdf_resp, "SERVICE INVOICE")
                self.assertContains(pdf_resp, "Chip Level Repair")
                self.assertNotContains(pdf_resp, "Customer Signature")
                self.assertNotContains(pdf_resp, "Service Expense / Spare Component")
                self.assertNotContains(pdf_resp, "Technician Labor Work")

    def test_all_website_routes_load_cleanly(self):
        # Public routes
        for url in [
            reverse("home"),
            reverse("track"),
            f"{reverse('track')}?q={self.service.service_id}",
            reverse("login"),
        ]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Failed on public route: {url}")

        # Staff & Admin routes
        self.client.force_login(self.admin_user)
        Expense.objects.create(
            service=self.service,
            expense_type="Labor",
            description="OS Install",
            amount=Decimal("200.00"),
            created_by=self.staff_profile,
        )
        Expense.objects.create(
            service=self.service,
            expense_type="Spare Part",
            description="SSD 256GB",
            amount=Decimal("1500.00"),
            created_by=self.staff_profile,
        )
        Payment.objects.create(
            service=self.service,
            amount=Decimal("1000.00"),
            payment_method="Cash",
            received_by=self.admin_staff,
        )

        # Staff dashboard works for regular staff user
        self.client.force_login(self.staff_user)
        staff_dash = self.client.get(reverse("staff_dashboard"))
        self.assertEqual(staff_dash.status_code, 200)

        # Admin & shared routes
        self.client.force_login(self.admin_user)
        auth_routes = [
            reverse("admin_dashboard"),
            reverse("staff_list"),
            reverse("staff_create"),
            reverse("staff_edit", args=[self.staff_profile.pk]),
            reverse("customer_list"),
            reverse("customer_create"),
            reverse("customer_detail", args=[self.customer.pk]),
            reverse("customer_edit", args=[self.customer.pk]),
            f"{reverse('customer_search_api')}?q=Arun",
            reverse("service_list"),
            reverse("service_create"),
            reverse("service_detail", args=[self.service.pk]),
            reverse("service_edit", args=[self.service.pk]),
            reverse("invoice_view", args=[self.service.pk]),
            f"{reverse('invoice_view', args=[self.service.pk])}?size=a5",
            reverse("ledger_list"),
            reverse("reports_monthly"),
            reverse("export_monthly_csv"),
            reverse("reports_yearly"),
            reverse("export_yearly_csv"),
            reverse("notification_list"),
        ]
        for url in auth_routes:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Failed on authenticated route: {url}")

        # Check monthly report net profit excludes Labor expense from parts cost:
        # Billed = 500 + 200 + 1500 - 100 = 2100; Parts cost = 1500; Net profit = 600
        monthly_resp = self.client.get(reverse("reports_monthly"))
        self.assertEqual(monthly_resp.context["total_billed"], Decimal("2100.00"))
        self.assertEqual(monthly_resp.context["total_parts"], Decimal("1500.00"))
        self.assertEqual(monthly_resp.context["net_profit"], Decimal("600.00"))
