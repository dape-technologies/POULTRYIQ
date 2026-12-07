from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
import time

from django.apps import apps
from django.conf import settings
from django.template import TemplateSyntaxError
from django.template.loader import get_template
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils.timezone import localdate

from .models import EndOfDayNote, Role, User
from .middleware import SESSION_ACTIVITY_KEY
from poultry.models import (
    ApprovalStatus, CleaningPhoto, CleaningRecord, FeedRecord, MortalityCause, MortalityRecord,
    PoultryBatch, PoultryHouse, egg_collection,
)
from expenses.models import ExpenseCategory, ExpenseTransaction
from health.models import SicknessReport
from inventory.models import Item, ItemCategory, ReorderRule, Store
from sales.models import Customer, CustomerPayment, SaleInvoice


class UserModelTests(TestCase):
    def setUp(self):
        self.supervisor_role = Role.objects.create(
            code=Role.RoleCode.SUPERVISOR,
            name="Supervisor",
        )
        self.worker_role = Role.objects.create(
            code=Role.RoleCode.WORKER,
            name="Farm Worker",
        )
        self.owner_role = Role.objects.create(
            code=Role.RoleCode.OWNER,
            name="Business Owner",
        )
        self.manager_role = Role.objects.create(
            code=Role.RoleCode.MANAGER,
            name="Farm Manager",
        )

    def test_display_name_uses_full_name_when_available(self):
        user = User.objects.create_user(
            username="manager1",
            password="StrongPass1",
            first_name="Grace",
            last_name="Auma",
            role=self.owner_role,
        )

        self.assertEqual(user.display_name, "Grace Auma")
        self.assertEqual(str(user), "Grace Auma")

    def test_role_code_and_authentication_state(self):
        user = User.objects.create_user(
            username="manager2",
            password="StrongPass1",
            role=self.owner_role,
            is_locked=True,
        )

        self.assertEqual(user.role_code, Role.RoleCode.OWNER)
        self.assertFalse(user.can_authenticate)

    def test_worker_and_supervisor_roles_require_house_assignment(self):
        self.assertTrue(User(role=self.worker_role).requires_house_assignment)
        self.assertTrue(User(role=self.supervisor_role).requires_house_assignment)
        self.assertFalse(User(role=self.manager_role).requires_house_assignment)
        self.assertFalse(User(role=self.owner_role).requires_house_assignment)


class SessionInactivityTests(TestCase):
    def setUp(self):
        role = Role.objects.create(code=Role.RoleCode.MANAGER, name="Farm Manager")
        self.user = User.objects.create_user(
            username="session-manager",
            password="StrongPass1",
            role=role,
        )
        self.client.force_login(self.user)

    def set_last_activity(self, timestamp):
        session = self.client.session
        session[SESSION_ACTIVITY_KEY] = timestamp
        session.save()

    def test_heartbeat_renews_an_active_session(self):
        previous = int(time.time()) - 60
        self.set_last_activity(previous)

        response = self.client.post(reverse("session_heartbeat"), HTTP_ACCEPT="application/json")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["active"])
        self.assertGreater(self.client.session[SESSION_ACTIVITY_KEY], previous)

    def test_expired_session_is_logged_out(self):
        self.set_last_activity(int(time.time()) - settings.SESSION_INACTIVITY_TIMEOUT - 1)

        response = self.client.post(reverse("session_heartbeat"), HTTP_ACCEPT="application/json")

        self.assertEqual(response.status_code, 401)
        self.assertTrue(response.json()["expired"])
        self.assertNotIn("_auth_user_id", self.client.session)


class SignupViewTests(TestCase):
    def setUp(self):
        self.worker_role = Role.objects.create(
            code=Role.RoleCode.WORKER,
            name="Farm Worker",
        )
        self.supervisor_role = Role.objects.create(
            code=Role.RoleCode.SUPERVISOR,
            name="Supervisor",
        )
        self.manager_role = Role.objects.create(
            code=Role.RoleCode.MANAGER,
            name="Farm Manager",
        )
        self.house = PoultryHouse.objects.create(
            house_code="HSE-02",
            name="Brooder House",
            capacity=800,
        )

    def test_public_signup_is_closed(self):
        response = self.client.get(reverse("signup"), follow=True)

        self.assertRedirects(response, reverse("login"))
        self.assertContains(response, "Ask a farm manager to create your account.")

    def test_signup_post_cannot_create_privileged_account(self):
        response = self.client.post(
            reverse("signup"),
            {
                "username": "manager1",
                "email": "manager1@example.com",
                "first_name": "Joel",
                "password": "StrongPass1",
                "password_confirm": "StrongPass1",
                "role": str(self.manager_role.id),
            },
        )

        self.assertRedirects(response, reverse("login"))
        self.assertFalse(User.objects.filter(username="manager1").exists())


class RoleAccessControlTests(TestCase):
    def setUp(self):
        worker_role = Role.objects.create(code=Role.RoleCode.WORKER, name="Farm Worker")
        self.worker = User.objects.create_user(
            username="restricted-worker",
            password="StrongPass1",
            role=worker_role,
        )
        house = PoultryHouse.objects.create(
            house_code="ACCESS-01",
            name="Access House",
            capacity=200,
        )
        self.worker.houses.add(house)

    def test_anonymous_user_cannot_open_management_pages(self):
        for url_name in ("eggrec", "suppliers", "inventory_management", "expense_form"):
            with self.subTest(url_name=url_name):
                response = self.client.get(reverse(url_name))
                self.assertRedirects(response, reverse("login"))

    def test_worker_cannot_open_management_pages_by_direct_url(self):
        self.client.force_login(self.worker)

        for url_name in (
            "eggrec",
            "suppliers",
            "inventory_management",
            "expense_form",
            "vaccination",
            "investor",
            "add_batch",
        ):
            with self.subTest(url_name=url_name):
                response = self.client.get(reverse(url_name))
                self.assertRedirects(response, reverse("workersdash"))


class TemplateSyntaxSmokeTests(SimpleTestCase):
    """Smoke test to fail fast on template syntax regressions."""

    @staticmethod
    def _collect_template_names(template_dir: Path) -> set[str]:
        if not template_dir.exists():
            return set()

        return {
            str(path.relative_to(template_dir)).replace("\\", "/")
            for path in template_dir.rglob("*.html")
        }

    def _project_template_names(self) -> list[str]:
        names: set[str] = set()

        for template_dir in settings.TEMPLATES[0].get("DIRS", []):
            names.update(self._collect_template_names(Path(template_dir)))

        for app_config in apps.get_app_configs():
            app_template_dir = Path(app_config.path) / "templates"
            names.update(self._collect_template_names(app_template_dir))

        return sorted(names)

    def test_all_templates_compile(self):
        failures = []

        for template_name in self._project_template_names():
            try:
                get_template(template_name)
            except TemplateSyntaxError as exc:
                failures.append(f"{template_name}: {exc}")

        self.assertFalse(
            failures,
            "Template syntax smoke test failures:\n" + "\n".join(failures),
        )


class LoginRedirectTests(TestCase):
    def setUp(self):
        self.worker_role = Role.objects.create(
            code=Role.RoleCode.WORKER,
            name="Farm Worker",
        )
        self.supervisor_role = Role.objects.create(
            code=Role.RoleCode.SUPERVISOR,
            name="Supervisor",
        )
        self.manager_role = Role.objects.create(
            code=Role.RoleCode.MANAGER,
            name="Farm Manager",
        )
        self.owner_role = Role.objects.create(
            code=Role.RoleCode.OWNER,
            name="Investor",
        )
        self.house = PoultryHouse.objects.create(
            house_code="HSE-03",
            name="Production House",
            capacity=1000,
        )

    def test_login_page_includes_desktop_hen_animation_and_still_fallback(self):
        response = self.client.get(reverse("login"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'images/login-hen-settle.webp')
        self.assertContains(response, 'media="(min-width: 768px) and (prefers-reduced-motion: no-preference)"')
        self.assertContains(response, 'images/login-hen-nest.webp')
        self.assertContains(response, 'media="(min-width: 768px)"')
        self.assertContains(response, 'alt="Brown hen sitting on eggs in a straw nest"')

    def test_failed_login_keeps_username_and_displays_persistent_error(self):
        response = self.client.post(reverse("login"), {
            "username": "  missing-user  ",
            "password": "Test-password-should-not-be-echoed",
        })

        self.assertContains(response, 'value="missing-user"')
        self.assertContains(response, "Invalid username or password.")
        self.assertContains(response, 'aria-describedby="login-messages"')
        self.assertNotContains(response, "Test-password-should-not-be-echoed")
        self.assertNotContains(response, "data-auto-dismiss")

    def test_login_page_refreshes_csrf_token_before_submit(self):
        response = self.client.get(reverse("login"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="login-form"')
        self.assertContains(response, "js/login-csrf.js")

    def test_worker_login_redirects_to_workers_dashboard(self):
        user = User.objects.create_user(
            username="worker-login",
            password="StrongPass1",
            role=self.worker_role,
        )
        user.houses.set([self.house])

        response = self.client.post(
            reverse("login"),
            {
                "username": "worker-login",
                "password": "StrongPass1",
            },
        )

        self.assertRedirects(response, reverse("workersdash"))

    def test_supervisor_login_redirects_to_supervisor_dashboard(self):
        user = User.objects.create_user(
            username="supervisor-login",
            password="StrongPass1",
            role=self.supervisor_role,
        )
        user.houses.set([self.house])

        response = self.client.post(
            reverse("login"),
            {
                "username": "supervisor-login",
                "password": "StrongPass1",
            },
        )

        self.assertRedirects(response, reverse("supdash"))

    def test_manager_login_redirects_to_main_dashboard(self):
        user = User.objects.create_user(
            username="manager-login",
            password="StrongPass1",
            role=self.manager_role,
        )

        response = self.client.post(
            reverse("login"),
            {
                "username": "manager-login",
                "password": "StrongPass1",
            },
        )

        self.assertRedirects(response, reverse("managerdash"))

    def test_manager_login_resolves_to_successful_dashboard_response(self):
        User.objects.create_user(
            username="manager-http-success",
            password="StrongPass1",
            role=self.manager_role,
        )

        response = self.client.post(
            reverse("login"),
            {
                "username": "manager-http-success",
                "password": "StrongPass1",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.resolver_match.url_name, "managerdash")
        self.assertEqual(int(self.client.session["_auth_user_id"]), response.context["user"].pk)

    def test_investor_login_redirects_to_investor_dashboard(self):
        User.objects.create_user(
            username="investor-login",
            password="StrongPass1",
            role=self.owner_role,
        )

        response = self.client.post(
            reverse("login"),
            {
                "username": "investor-login",
                "password": "StrongPass1",
            },
        )

        self.assertRedirects(response, reverse("investor"))


class NavSidebarVisibilityTests(TestCase):
    """Assert that each role sees exactly its own nav/sidebar chrome."""

    def setUp(self):
        self.house = PoultryHouse.objects.create(
            house_code="HSE-NAV",
            name="Nav Test House",
            capacity=500,
        )
        self.worker_role = Role.objects.create(code=Role.RoleCode.WORKER, name="Farm Worker")
        self.supervisor_role = Role.objects.create(code=Role.RoleCode.SUPERVISOR, name="Supervisor")
        self.manager_role = Role.objects.create(code=Role.RoleCode.MANAGER, name="Farm Manager")
        self.owner_role = Role.objects.create(code=Role.RoleCode.OWNER, name="Investor")

        self.worker = User.objects.create_user(username="nav-worker", password="Pass1234!", role=self.worker_role)
        self.worker.houses.set([self.house])

        self.supervisor = User.objects.create_user(username="nav-sup", password="Pass1234!", role=self.supervisor_role)
        self.supervisor.houses.set([self.house])

        self.manager = User.objects.create_user(username="nav-manager", password="Pass1234!", role=self.manager_role)
        self.investor = User.objects.create_user(username="nav-investor", password="Pass1234!", role=self.owner_role)

    # ------------------------------------------------------------------ worker
    def test_worker_sees_worker_sidebar_on_workersdash(self):
        self.client.force_login(self.worker)
        response = self.client.get(reverse("workersdash"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="workerSidebar"')
        self.assertContains(response, "Worker Panel")

    def test_worker_does_not_see_other_sidebars(self):
        self.client.force_login(self.worker)
        response = self.client.get(reverse("workersdash"))

        self.assertNotContains(response, 'id="supervisorSidebar"')
        self.assertNotContains(response, 'id="managerSidebar"')
        self.assertNotContains(response, 'id="investorNavbar"')
        self.assertNotContains(response, "css/manager-ui.css")
        self.assertNotContains(response, "Supervisor Panel")

    # -------------------------------------------------------------- supervisor
    def test_supervisor_sees_supervisor_sidebar_on_supdash(self):
        self.client.force_login(self.supervisor)
        response = self.client.get(reverse("supdash"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="supervisorSidebar"')
        self.assertContains(response, "Supervisor Panel")

    def test_supervisor_does_not_see_other_sidebars(self):
        self.client.force_login(self.supervisor)
        response = self.client.get(reverse("supdash"))

        self.assertNotContains(response, 'id="workerSidebar"')
        self.assertNotContains(response, 'id="managerSidebar"')
        self.assertNotContains(response, 'id="investorNavbar"')
        self.assertNotContains(response, "css/manager-ui.css")
        self.assertNotContains(response, "Worker Panel")

    # --------------------------------------------------------------- manager
    def test_manager_sees_manager_sidebar_on_dashboard(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("managerdash"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="managerSidebar"')
        self.assertContains(response, "css/manager-ui.css")
        self.assertContains(response, "Needs attention")
        self.assertContains(response, "Nothing to review here")
        self.assertNotContains(response, "Low-stock items")
        self.assertContains(response, "Today at a glance")
        self.assertNotContains(response, 'class="home-return"')

    def test_manager_dashboard_attention_links_to_existing_workflows(self):
        batch = PoultryBatch.objects.create(
            batch_code="NAV-BATCH",
            house=self.house,
            date_stocked=date.today(),
            initial_quantity=12000,
            initial_age_days=2,
            created_by=self.manager,
        )
        MortalityRecord.objects.create(
            batch=batch, record_date=date.today(), number_dead=2,
            reported_by=self.worker, status=ApprovalStatus.APPROVED,
        )
        MortalityRecord.objects.create(
            batch=batch, record_date=date.today(), number_dead=1,
            reported_by=self.worker, status=ApprovalStatus.PENDING,
        )
        SaleInvoice.objects.create(
            invoice_no="NAV-ORDER", invoice_date=date.today(), created_by=self.manager,
        )
        store = Store.objects.create(name="Navigation Test Store")
        category = ItemCategory.objects.create(code="NAV", name="Navigation Test Items")
        item = Item.objects.create(name="Navigation Test Item", category=category)
        ReorderRule.objects.create(store=store, item=item, minimum_level=1, reorder_level=2)
        self.client.force_login(self.manager)
        response = self.client.get(reverse("managerdash"))

        self.assertContains(response, "Submissions to review")
        self.assertContains(response, "Deaths recorded today")
        self.assertContains(response, "Orders awaiting delivery")
        self.assertContains(response, "12,000")
        self.assertContains(response, "Low-stock items")
        self.assertNotContains(response, "Nothing to review here")
        for route in ("supapproval", "supdash", "orderview", "inventory_management",
                      "birds", "eggrec", "feedrec", "view_sickness", "treatment",
                      "vaccine_report", "receivables", "expenses", "salaries",
                      "expense_form", "chart_of_accounts"):
            with self.subTest(route=route):
                self.assertEqual(self.client.get(reverse(route)).status_code, 200)

    def test_manager_does_not_see_other_sidebars(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("managerdash"))

        self.assertNotContains(response, 'id="workerSidebar"')
        self.assertNotContains(response, 'id="supervisorSidebar"')
        self.assertNotContains(response, 'id="investorNavbar"')
        self.assertNotContains(response, "Worker Panel")
        self.assertNotContains(response, "Supervisor Panel")

    def test_manager_egg_chart_keeps_zeroes_and_gaps_and_only_counts_approved_records(self):
        today = localdate()
        batch = PoultryBatch.objects.create(
            batch_code="CHART-BATCH",
            house=self.house,
            date_stocked=today - timedelta(days=60),
            initial_quantity=100,
            initial_age_days=120,
            created_by=self.manager,
        )
        for days_ago, count, status in (
            (0, 12, ApprovalStatus.APPROVED),
            (0, 8, ApprovalStatus.APPROVED),
            (0, 99, ApprovalStatus.PENDING),
            (1, 0, ApprovalStatus.APPROVED),
            (29, 35, ApprovalStatus.APPROVED),
            (30, 99, ApprovalStatus.APPROVED),
            (-1, 99, ApprovalStatus.APPROVED),
        ):
            egg_collection.objects.create(
                batch=batch, collected_by=self.worker,
                collection_date=today - timedelta(days=days_ago), eggs_collected=count, status=status,
            )
        self.client.force_login(self.manager)
        url = reverse("managerdash")
        response = self.client.get(url)
        self.assertEqual(response.context["eggs_today"], 20)
        self.assertEqual(len(response.context["egg_series"]), 7)
        self.assertEqual([day["total"] for day in response.context["egg_series"][-3:]], [None, 0, 20])
        self.assertContains(response, "No approved record")
        self.assertContains(response, 'id="manager-egg-series"')

        extended = self.client.get(url, {"period": "30"})
        self.assertEqual(len(extended.context["egg_series"]), 30)
        self.assertEqual(extended.context["egg_series"][0]["total"], 35)

    def test_manager_workflows_render_manager_content_without_changing_shared_roles(self):
        today = localdate()
        batch = PoultryBatch.objects.create(
            batch_code="APPROVAL-BATCH", house=self.house, date_stocked=today,
            initial_quantity=100, initial_age_days=120, created_by=self.manager,
        )
        eggs = egg_collection.objects.create(
            batch=batch, collection_date=today, collected_by=self.worker, eggs_collected=12,
        )
        feed = FeedRecord.objects.create(
            batch=batch, record_date=today, recorded_by=self.worker, quantity_kg=10,
        )
        cleaning = CleaningRecord.objects.create(
            batch=batch, record_date=today, recorded_by=self.worker, house_cleaned=True,
        )
        photo = CleaningPhoto.objects.create(
            cleaning_record=cleaning, image="cleaning_photos/manager-review-test.png", uploaded_by=self.worker,
        )
        mortality = MortalityRecord.objects.create(
            batch=batch, record_date=today, reported_by=self.worker, number_dead=1,
        )
        self.client.force_login(self.manager)
        for tab, record, label in (
            ("eggs", eggs, "12 eggs"), ("feed", feed, "10 kg"),
            ("cleaning", cleaning, "House cleaned"), ("mortality", mortality, "Deaths"),
        ):
            with self.subTest(tab=tab):
                response = self.client.get(reverse("supapproval"), {"tab": tab})
                self.assertContains(response, f'href="?tab={tab}" aria-current="page"')
                self.assertContains(response, 'id="approveModal"')
                review_url = reverse(f"sup_approve_{tab}", args=[record.pk])
                self.assertContains(response, f'data-url="{review_url}"', count=2)
                self.assertContains(response, label)
                if tab == "cleaning":
                    self.assertContains(response, f'data-photo-src="{photo.image.url}"')

        approval = self.client.post(reverse("sup_approve_eggs", args=[eggs.pk]), {"action": "approve"})
        self.assertRedirects(approval, reverse("supapproval"))
        eggs.refresh_from_db()
        self.assertEqual(eggs.status, ApprovalStatus.APPROVED)

        SaleInvoice.objects.create(
            invoice_no="UI-ORDER", invoice_date=today, created_by=self.manager,
        )
        available = self.client.get(reverse("orderview"))
        self.assertContains(available, "Items and payment details")
        self.assertNotContains(available, 'name="action" value="deliver"')
        orders = self.client.get(reverse("orders"))
        self.assertContains(orders, 'name="action" value="deliver"')
        self.assertContains(orders, 'name="action" value="cancel"')

        inventory = self.client.get(reverse("inventory_management"))
        self.assertContains(inventory, 'id="manager-stock-title"')
        self.assertContains(inventory, 'id="purchaseCreditTerms"')

        self.client.force_login(self.supervisor)
        shared = self.client.get(reverse("supapproval"))
        self.assertContains(shared, 'id="approvalTabs"')
        self.assertNotContains(shared, 'class="manager-page"')

    # --------------------------------------------------------------- investor
    def test_investor_sees_investor_navbar_on_investor_page(self):
        self.client.force_login(self.investor)
        response = self.client.get(reverse("investor"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="investorNavbar"')
        self.assertContains(response, "Investment overview")
        self.assertNotContains(response, "css/manager-ui.css")

    def test_investor_does_not_see_sidebars(self):
        self.client.force_login(self.investor)
        response = self.client.get(reverse("investor"))

        self.assertNotContains(response, 'id="workerSidebar"')
        self.assertNotContains(response, 'id="supervisorSidebar"')
        self.assertNotContains(response, 'id="managerSidebar"')
        self.assertNotContains(response, "Worker Panel")
        self.assertNotContains(response, "Supervisor Panel")


class ManagerRegisterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        role = Role.objects.create(code=Role.RoleCode.MANAGER, name="Farm Manager")
        cls.manager = User.objects.create_user(username="register-manager", role=role)
        cls.house = PoultryHouse.objects.create(house_code="REG-01", name="North House", capacity=500)
        cls.today = localdate()
        cls.batch = PoultryBatch.objects.create(
            batch_code="REGISTER-BATCH", house=cls.house, date_stocked=cls.today,
            initial_quantity=100, initial_age_days=120, created_by=cls.manager, breed="Layers",
        )

    def setUp(self):
        self.client.force_login(self.manager)

    def test_manager_module_entry_points_load_the_workflow_shell(self):
        for route in (
            "vaccination", "vaccine_report", "inventory_management", "store", "suppliers",
            "manager_requisitions", "salaries", "salary_history", "hourly_wages", "salary_bonuses",
            "manager_welfare", "advance_register", "staff_profiles", "manage_users", "add_user",
            "alerts:inbox", "alerts:send_message", "alerts:send_bulk_message", "end_of_day", "feedrec",
        ):
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertContains(response, 'class="manager-ui manager-workflow"')
                self.assertContains(response, "js/manager-registers.js")
                self.assertContains(response, "poultry-wordmark")

    def test_named_workflows_render_the_new_registers_and_forms(self):
        from alerts.models import Alert, AlertType
        from payroll.models import SalaryPayment

        salary = SalaryPayment.objects.create(
            employee=self.manager, period_month="2099-01", amount=1000, net_pay=1000,
        )
        worker_role = Role.objects.create(code=Role.RoleCode.WORKER, name="Worker")
        worker = User.objects.create_user(username="register-worker", role=worker_role)
        alert_type, _ = AlertType.objects.get_or_create(code="DIRECT", defaults={"name": "Direct message"})
        alert = Alert.objects.create(alert_type=alert_type, receiver=self.manager, title="Follow up", message="Check inventory.")
        pages = (
            ("vaccination", (), 1, "Schedule and flock"),
            ("vaccine_report", (), 1, "manager-filter-bar"),
            ("store", (), 2, "Stock and quantity"),
            ("suppliers", (), 1, "Contact and registration"),
            ("manager_requisitions", (), 2, "Pending requests"),
            ("pending_salaries", ("2099-01",), 1, "salary-pay-form"),
            ("salary_history", (), 1, "Pay breakdown"),
            ("hourly_wages", (), 1, "Add work hours"),
            ("salary_bonuses", (), 1, "Grant Bonus"),
            ("edit_salary", (salary.pk,), 0, "Correction reason"),
            ("manager_welfare", (), 1, "Pending requests"),
            ("advance_register", (), 1, "Search advances"),
            ("staff_profiles", (), 1, "Search Staff"),
            ("staff_profile_detail", (self.manager.pk,), 6, "Employee Documents"),
            ("edit_staff_profile", (self.manager.pk,), 0, "Identity and contact"),
            ("manage_users", (), 1, "Search Users"),
            ("add_user", (), 0, "Account and identity"),
            ("edit_user", (worker.pk,), 0, "Account and identity"),
            ("alerts:inbox", (), 0, "manager-message-list"),
            ("alerts:detail", (alert.pk,), 0, "manager-panel-body"),
            ("alerts:send_message", (), 0, "manager-form"),
            ("alerts:send_bulk_message", (), 0, "manager-form"),
            ("end_of_day", (), 0, "manager-day-picker"),
        )
        for route, args, register_count, marker in pages:
            with self.subTest(route=route):
                response = self.client.get(reverse(route, args=args))
                self.assertContains(response, "manager-workflow-page")
                self.assertContains(response, "manager-responsive-register", count=register_count)
                self.assertContains(response, marker)
                self.assertNotContains(response, '<table class="table ')

        payroll = self.client.get(reverse("pending_salaries", args=["2099-01"]))
        self.assertContains(payroll, 'name="salary_ids"', count=1)
        self.assertContains(payroll, f'name="payment_amount_{salary.pk}"', count=1)
        self.assertContains(payroll, 'class="manager-register-label"')

    def test_vaccination_filters_keep_each_routes_status_parameter(self):
        for route, field in (("vaccination", "vac_status"), ("vaccine_report", "status")):
            with self.subTest(route=route):
                response = self.client.get(reverse(route), {field: "SCHEDULED", "vaccine": "Sample"})
                self.assertContains(response, f'name="{field}"')
                self.assertContains(response, 'value="SCHEDULED" selected')
                self.assertContains(response, 'value="Sample"')
                self.assertContains(response, "Apply filters")

    def test_invalid_workflow_forms_keep_the_new_layout_and_validation_feedback(self):
        vaccination = self.client.post(reverse("vaccination"), {
            "form_action": "create_schedule",
            "house": self.house.pk,
            "vaccine_name": "Preview schedule",
        })
        self.assertContains(vaccination, 'class="manager-panel manager-form-disclosure" open')
        self.assertContains(vaccination, 'value="Preview schedule"')
        self.assertContains(vaccination, "Please choose a scheduled date.")

        message = self.client.post(reverse("alerts:send_message"), {"title": "Draft message"})
        self.assertContains(message, 'class="invalid-feedback d-block"')
        self.assertContains(message, 'value="Draft message"')

    def test_birds_submits_explicit_filters_and_exposes_details(self):
        url = reverse("birds")
        response = self.client.get(url, {"house": self.house.pk, "status": "ACTIVE"})
        self.assertContains(response, 'class="manager-register-table"')
        self.assertContains(response, 'class="manager-mobile-records manager-record-list"')
        self.assertContains(response, "REGISTER-BATCH")
        self.assertContains(response, "Predicted first lay")
        self.assertContains(response, "Apply filters")
        self.assertContains(response, f'href="{url}">Clear filters')
        self.assertNotRegex(response.content.decode(), r'<form[^>]*\bdata-auto-filter="true"')
        self.assertContains(self.client.get(url, {"status": "CLOSED"}), "No batches found")

    def test_egg_pagination_retains_filters_and_net_good_eggs_excludes_rejections(self):
        egg_collection.objects.bulk_create([
            egg_collection(
                batch=self.batch, collected_by=self.manager, collection_date=self.today,
                eggs_collected=34, eggs_rejected=4, status=ApprovalStatus.APPROVED,
            )
            for _ in range(21)
        ])
        url = reverse("eggrec")
        response = self.client.get(url, {"status": "APPROVED", "date": self.today.isoformat(), "page": 2})
        self.assertEqual(response.context["page_obj"].number, 2)
        self.assertEqual(response.context["records"][0].net_good_eggs, 30)
        self.assertContains(response, 'class="manager-table-number">30</td>')
        self.assertContains(response, "status=APPROVED&amp;date=" + self.today.isoformat() + "&amp;page=1")
        self.assertNotContains(response, 'name="page"')
        invalid = self.client.get(url, {"date": "2026-02-30"})
        self.assertContains(invalid, "Enter a valid collection date.")
        self.assertContains(invalid, 'aria-describedby="manager-filter-date-error"')
        self.assertNotContains(invalid, 'class="manager-register-table"')

    def test_health_search_restricts_records_and_keeps_photo_and_actions(self):
        SicknessReport.objects.create(
            date=self.today, house=self.house.name, house_ref=self.house, batch=self.batch,
            affected=2, action="crowd", bird_identifier="CASE-ONE", symptoms="Reduced appetite",
            image="sickness/register-example.webp", reported_by=self.manager,
        )
        url = reverse("view_sickness")
        response = self.client.get(url, {"disease": "appetite", "start": self.today.isoformat()})
        self.assertContains(response, "CASE-ONE")
        self.assertContains(response, "Reduced appetite")
        self.assertContains(response, 'data-photo-preview', count=2)
        self.assertContains(response, reverse("report_sickness"))
        self.assertContains(response, reverse("treatment"))
        self.assertContains(self.client.get(url, {"disease": "no match"}), "No sickness records found")
        for filters, error in (
            ({"start": "invalid"}, "Enter a valid date."),
            ({"start": "2026-02-02", "end": "2026-02-01"}, "End date must be on or after the start date."),
        ):
            with self.subTest(filters=filters):
                invalid = self.client.get(url, filters)
                self.assertContains(invalid, error)
                self.assertNotContains(invalid, "CASE-ONE")

    def test_manager_has_two_labeled_pickers_and_separate_alert_sound_button(self):
        response = self.client.get(reverse("birds"))
        self.assertContains(response, "<span>Appearance</span>", count=2)
        self.assertContains(response, "<select data-theme-picker>", count=2)
        self.assertNotContains(response, "data-theme-toggle")
        self.assertContains(response, "data-alert-sound-toggle", count=1)


class InvestorWorkflowPageTests(TestCase):
    """Investor workflows remain accessible after UI-only changes."""

    def setUp(self):
        owner_role = Role.objects.create(code=Role.RoleCode.OWNER, name="Investor")
        self.investor = User.objects.create_user(
            username="workflow-investor",
            password="StrongPass1",
            role=owner_role,
        )
        self.client.force_login(self.investor)

    def test_overview_returns_http_200(self):
        response = self.client.get(reverse("investor"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Investment overview")

    def test_valuation_returns_http_200(self):
        response = self.client.get(reverse("valuation"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Owner valuation")

    def test_reports_returns_http_200_and_builds_balance_sheet(self):
        response = self.client.get(reverse("investor_reports"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Fixed-assets snapshot")
        self.assertIn("bs_data", response.context)


class EndOfDayViewTests(TestCase):
    def setUp(self):
        self.summary_date = date(2026, 9, 27)
        manager_role = Role.objects.create(code=Role.RoleCode.MANAGER, name="Farm Manager")
        self.manager = User.objects.create_user(
            username="eod-manager",
            password="StrongPass1",
            role=manager_role,
        )
        self.client.force_login(self.manager)

        house = PoultryHouse.objects.create(
            house_code="EOD-01",
            name="End of Day House",
            capacity=500,
        )
        self.batch = PoultryBatch.objects.create(
            batch_code="EOD-BATCH",
            house=house,
            date_stocked=self.summary_date,
            initial_quantity=400,
            initial_age_days=140,
            created_by=self.manager,
        )
        self.customer = Customer.objects.create(name="End of Day Customer")
        self.expense_category = ExpenseCategory.objects.create(
            code="EOD",
            name="End of Day Expense",
        )

    def test_summary_calculates_selected_date_and_excludes_invalid_records(self):
        egg_collection.objects.create(
            batch=self.batch,
            collection_date=self.summary_date,
            eggs_collected=120,
            eggs_rejected=5,
            status=ApprovalStatus.APPROVED,
            collected_by=self.manager,
        )
        egg_collection.objects.create(
            batch=self.batch,
            collection_date=self.summary_date,
            eggs_collected=999,
            status=ApprovalStatus.REJECTED,
            collected_by=self.manager,
        )

        invoice = SaleInvoice.objects.create(
            invoice_no="EOD-INV-001",
            customer=self.customer,
            invoice_date=self.summary_date,
            total_amount=Decimal("1000.00"),
            status=SaleInvoice.Status.ISSUED,
            created_by=self.manager,
        )
        SaleInvoice.objects.create(
            invoice_no="EOD-INV-CANCELLED",
            customer=self.customer,
            invoice_date=self.summary_date,
            total_amount=Decimal("9999.00"),
            status=SaleInvoice.Status.CANCELLED,
            created_by=self.manager,
        )
        CustomerPayment.objects.create(
            invoice=invoice,
            customer=self.customer,
            payment_date=self.summary_date,
            amount=Decimal("500.00"),
            received_by=self.manager,
        )

        ExpenseTransaction.objects.create(
            expense_date=self.summary_date,
            category=self.expense_category,
            description="Included expense",
            total_amount=Decimal("250.00"),
            period_year=self.summary_date.year,
            period_month=self.summary_date.month,
            status=ExpenseTransaction.Status.APPROVED,
            created_by=self.manager,
        )
        ExpenseTransaction.objects.create(
            expense_date=self.summary_date,
            category=self.expense_category,
            description="Rejected expense",
            total_amount=Decimal("900.00"),
            period_year=self.summary_date.year,
            period_month=self.summary_date.month,
            status=ExpenseTransaction.Status.REJECTED,
            created_by=self.manager,
        )

        cause = MortalityCause.objects.create(name="Test cause")
        MortalityRecord.objects.create(
            batch=self.batch,
            record_date=self.summary_date,
            number_dead=3,
            cause=cause,
            status=ApprovalStatus.APPROVED,
            reported_by=self.manager,
        )
        MortalityRecord.objects.create(
            batch=self.batch,
            record_date=self.summary_date,
            number_dead=20,
            cause=cause,
            status=ApprovalStatus.REJECTED,
            reported_by=self.manager,
        )

        response = self.client.get(reverse("end_of_day"), {"date": self.summary_date.isoformat()})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["eggs"], "120")
        self.assertEqual(response.context["eggs_rejected"], "5")
        self.assertEqual(response.context["net_eggs"], "115")
        self.assertEqual(response.context["sales"], "UGX 1,000.00")
        self.assertEqual(response.context["cash_received"], "UGX 500.00")
        self.assertEqual(response.context["expenses"], "UGX 250.00")
        self.assertEqual(response.context["deaths"], "3")
        self.assertEqual(response.context["operating_result"], "UGX 750.00")
        self.assertEqual(response.context["activity_count"], 5)

    def test_manager_notes_are_saved_and_loaded_by_date(self):
        response = self.client.post(
            reverse("end_of_day"),
            {"date": self.summary_date.isoformat(), "notes": "Inspect feed stock tomorrow."},
        )

        self.assertRedirects(
            response,
            f"{reverse('end_of_day')}?date={self.summary_date.isoformat()}",
        )
        note = EndOfDayNote.objects.get(summary_date=self.summary_date)
        self.assertEqual(note.notes, "Inspect feed stock tomorrow.")
        self.assertEqual(note.updated_by, self.manager)

        response = self.client.get(reverse("end_of_day"), {"date": self.summary_date.isoformat()})
        self.assertContains(response, "Inspect feed stock tomorrow.")
