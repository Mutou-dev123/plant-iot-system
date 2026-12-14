# テスト対象：植物のアーカイブ・復元画面
# 確認すること
# - アーカイブ前後の一覧表示、デバイスの割当、過去ログの保持
# - 復元時のデバイスの割当と、アーカイブ・復元のHTTPメソッド

from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from dashboard.models import Device, Plant, SensorLog
from ..services.backup_service import BackupUsbStatus


class PlantArchiveTests(TestCase):

    def setUp(self):
        user = get_user_model().objects.create_user("owner")
        self.client.force_login(user)
        self.plant = Plant.objects.create(custom_name="テスト植物")
        self.device = Device.objects.create(
            device_name="test_device",
            plant=self.plant,
        )
        self.log = SensorLog.objects.create(
            device=self.device,
            plant=self.plant,
            measured_at=timezone.now(),
        )

    # アーカイブすると植物は専用一覧に移り、デバイスの割当は解除され、過去ログは残る。
    def test_archive_hides_plant_and_unassigns_device_but_keeps_log(self):
        response = self.client.post(
            reverse("plant_archive", args=[self.plant.pk])
        )

        self.assertRedirects(response, reverse("plant_list"))

        self.plant.refresh_from_db()
        self.device.refresh_from_db()
        self.log.refresh_from_db()

        self.assertTrue(self.plant.is_archived)
        self.assertIsNone(self.device.plant_id)
        self.assertEqual(self.log.plant_id, self.plant.pk)

        active_response = self.client.get(reverse("plant_list"))
        archived_response = self.client.get(
            reverse("plant_archived_list")
        )

        self.assertNotContains(active_response, "テスト植物")
        self.assertContains(archived_response, "テスト植物")

    # 植物を復元するとアーカイブ状態は解除され、デバイスは未割当のままになる。
    def test_restore_does_not_reassign_device(self):
        self.plant.is_archived = True
        self.plant.save(update_fields=["is_archived"])
        self.device.plant = None
        self.device.save(update_fields=["plant"])

        response = self.client.post(
            reverse("plant_restore", args=[self.plant.pk])
        )

        self.assertRedirects(response, reverse("plant_archived_list"))

        self.plant.refresh_from_db()
        self.device.refresh_from_db()

        self.assertFalse(self.plant.is_archived)
        self.assertIsNone(self.device.plant_id)

    # アーカイブと復元のURLにGETでアクセスすると、どちらも405を返す。
    def test_archive_and_restore_require_post(self):
        archive_response = self.client.get(
            reverse("plant_archive", args=[self.plant.pk])
        )
        restore_response = self.client.get(
            reverse("plant_restore", args=[self.plant.pk])
        )

        self.assertEqual(archive_response.status_code, 405)
        self.assertEqual(restore_response.status_code, 405)


class DashboardChartTests(TestCase):

    def setUp(self):
        user = get_user_model().objects.create_user(username="owner")
        self.client.force_login(user)

    # 先頭の欠損は残し、有効性がある箇所から温度・湿度を前方補完する。
    def test_initial_chart_forward_fills_temperature_and_humidity(self):
        device = Device.objects.create(device_name="dashboard-chart-device")
        start = timezone.now()
        measurements = [
            (None, None), (21, 40), (None, None), (23, 45), (None, None)
        ]
        for offset, (temperature, humidity) in enumerate(measurements):
            SensorLog.objects.create(
                device=device,
                measured_at=start + timedelta(minutes=offset),
                temperature=temperature,
                humidity=humidity,
            )

        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["temp_data"], [None, 21, 21, 23, 23])
        self.assertEqual(response.context["humidity_data"], [None, 40, 40, 45, 45])


class WebAuthenticationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.credentials = {
            "username": "test-owner",
            "password": "local-test-password",
        }
        get_user_model().objects.create_user(**cls.credentials)

    # ログイン後は元の画面に戻り、ログアウト後は再びログインが必要になる。
    def test_login_and_logout(self):
        client = Client(enforce_csrf_checks=True)
        login_url = reverse("login")
        logout_url = reverse("logout")
        target = reverse("plant_list")
        login_redirect = f"{login_url}?next={target}"

        response = client.get(target, follow=True)
        self.assertRedirects(response, login_redirect)
        self.assertContains(response, f'name="next" value="{target}"')
        self.assertNotContains(response, 'class="sidebar-user"')

        response = client.post(
            login_url,
            {
                **self.credentials,
                "next": target,
                "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
            },
        )
        self.assertRedirects(response, target)
        response = client.get(target)
        self.assertContains(response, f'ログイン中：{self.credentials["username"]}')

        self.assertEqual(client.get(logout_url).status_code, 405)
        self.assertEqual(client.post(logout_url).status_code, 403)

        response = client.post(
            logout_url,
            {"csrfmiddlewaretoken": client.cookies["csrftoken"].value},
        )
        self.assertRedirects(response, login_url)
        response = client.get(target, follow=True)
        self.assertRedirects(response, login_redirect)
        self.assertNotContains(response, 'class="sidebar-user"')

    # ログイン画面を直接開いた場合、ログイン後はダッシュボードへ移動する。
    def test_login_without_next_redirects_to_dashboard(self):
        response = self.client.post(reverse("login"), self.credentials)

        self.assertRedirects(response, reverse("dashboard"))

    # パスワードが誤っている場合はエラーが表示される。
    def test_wrong_password_keeps_user_anonymous(self):
        response = self.client.post(
            reverse("login"),
            {**self.credentials, "password": "wrong-password"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    # 未ログインで画面を開くと、元のURLを保持してログイン画面に移動する。
    def test_anonymous_user_is_redirected_to_login(self):
        plant = Plant.objects.create(custom_name="テスト植物")
        device = Device.objects.create(device_name="test_device")
        routes = (
            ("dashboard", []),
            ("daily_summary_list", []),
            ("plant_list", []),
            ("plant_archived_list", []),
            ("plant_create", []),
            ("plant_detail", [plant.pk]),
            ("plant_edit", [plant.pk]),
            ("device_list", []),
            ("device_create", []),
            ("device_detail", [device.pk]),
            ("device_edit", [device.pk]),
        )

        for name, args in routes:
            with self.subTest(name=name):
                url = reverse(name, args=args)
                query = urlencode({"next": url}, safe="/")

                self.assertRedirects(
                    self.client.get(url),
                    f"/accounts/login/?{query}",
                    fetch_redirect_response=False,
                )

    # 未ログインのPOSTでは、植物のアーカイブやデバイスの削除はできない。
    def test_anonymous_post_does_not_change_data(self):
        plant = Plant.objects.create(custom_name="テスト植物")
        device = Device.objects.create(device_name="test_device")
        routes = (
            ("plant_archive", plant.pk),
            ("device_delete", device.pk),
        )

        for name, pk in routes:
            with self.subTest(name=name):
                url = reverse(name, args=[pk])
                query = urlencode({"next": url}, safe="/")

                self.assertRedirects(
                    self.client.post(url),
                    f"/accounts/login/?{query}",
                    fetch_redirect_response=False,
                )

        plant.refresh_from_db()
        with self.subTest(operation="plant_archive"):
            self.assertFalse(plant.is_archived)
        with self.subTest(operation="device_delete"):
            self.assertTrue(Device.objects.filter(pk=device.pk).exists())


class BackupPageTests(TestCase):

    # USB の状態を差し替え、表示と空き容量の有無を確認する。
    def test_backup_page_shows_usb_status(self):
        user = get_user_model().objects.create_superuser(username="backup-admin")
        self.client.force_login(user)

        statuses = [
            BackupUsbStatus("未設定"),
            BackupUsbStatus("未接続"),
            BackupUsbStatus("接続済み・未マウント"),
            BackupUsbStatus("マウント済み", free_bytes=1024),
            BackupUsbStatus("マウント済み", free_bytes=0),
            BackupUsbStatus("状態を取得できません"),
        ]

        for status in statuses:
            with self.subTest(status=status):
                with patch("dashboard.admin.backup.get_usb_status", return_value=status):
                    response = self.client.get(reverse("admin_backup"))

                self.assertContains(response, f"USB の状態：{status.label}")
                if status.free_bytes is None:
                    self.assertNotContains(response, "空き容量：")
                else:
                    self.assertContains(response, "空き容量：")

    # 一般スタッフはバックアップ画面を開けない。
    def test_backup_page_requires_superuser(self):
        user = get_user_model().objects.create_user(
            username="backup-staff",
            is_staff=True,
        )
        self.client.force_login(user)

        with patch("dashboard.admin.backup.get_usb_status") as get_usb_status:
            response = self.client.get(reverse("admin_backup"))

        self.assertEqual(response.status_code, 403)
        get_usb_status.assert_not_called()


class BackupActionTests(TestCase):
    actions = (
        ("admin_backup_run", "obserleaf-backup.service"),
        ("admin_backup_unmount", "obserleaf-backup-unmount.service"),
    )

    @classmethod
    def setUpTestData(cls):
        cls.superuser = get_user_model().objects.create_superuser(
            username="backup-action-admin",
        )
        cls.staff = get_user_model().objects.create_user(
            username="backup-action-staff",
            is_staff=True,
        )

    # GET と CSRF トークンなしの POST ではユニットを起動しない。
    def test_backup_actions_require_post_and_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.superuser)

        with patch("dashboard.admin.backup.subprocess.run") as run:
            for url_name, _ in self.actions:
                with self.subTest(url_name=url_name):
                    url = reverse(url_name)
                    self.assertEqual(client.get(url).status_code, 405)
                    self.assertEqual(client.post(url).status_code, 403)

        run.assert_not_called()

    # 一般スタッフの POST ではユニットを起動しない。
    def test_backup_actions_require_superuser(self):
        self.client.force_login(self.staff)

        with patch("dashboard.admin.backup.subprocess.run") as run:
            for url_name, _ in self.actions:
                with self.subTest(url_name=url_name):
                    response = self.client.post(reverse(url_name))
                    self.assertEqual(response.status_code, 403)

        run.assert_not_called()

    # CSRF トークン付きの POST で、操作に対応したユニットだけを起動する。
    def test_backup_actions_start_fixed_units(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.superuser)

        with patch(
            "dashboard.admin.backup.get_usb_status",
            return_value=BackupUsbStatus("未設定"),
        ):
            page = client.get(reverse("admin_backup"))

        token = client.cookies["csrftoken"].value
        for url_name, unit in self.actions:
            with self.subTest(url_name=url_name):
                url = reverse(url_name)
                self.assertContains(page, f'action="{url}"')

                with patch("dashboard.admin.backup.subprocess.run") as run:
                    response = client.post(
                        url,
                        {"csrfmiddlewaretoken": token, "unit": "obserleaf.service"},
                    )

                self.assertRedirects(
                    response,
                    reverse("admin_backup"),
                    fetch_redirect_response=False,
                )
                run.assert_called_once_with(
                    ["/usr/bin/systemctl", "--no-block", "--no-ask-password", "start", unit],
                    check=True,
                    timeout=5,
                )