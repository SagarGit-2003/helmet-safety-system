from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse
from vehicles.models import Vehicle
from violations.models import Offence, AnonymousViolation, AnonymousRider, UserProfile, Organization
from datetime import timedelta
from django.utils import timezone

User = get_user_model()

class HelmetSafetySystemTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username='rider_john',
            email='john@work.com',
            password='Password123!',
            work_email='john@work.com'
        )
        self.profile = UserProfile.objects.create(
            user=self.user,
            work_email='john@work.com',
            phone_number='9876543210'
        )
        self.vehicle = Vehicle.objects.create(
            user=self.user,
            plate_number='MH12AB1234'
        )
        self.officer = User.objects.create_superuser(
            username='officer_smith',
            email='officer@police.gov',
            password='AdminPassword123!'
        )
        self.org = Organization.objects.create(
            name='Smith Enforcement Corp',
            admin=self.officer
        )
        self.profile.organization = self.org
        self.profile.save()
        self.vehicle.organization = self.org
        self.vehicle.save()

    def test_login_with_work_email(self):
        """Verify user can authenticate using their work email."""
        login_successful = self.client.login(username='john@work.com', password='Password123!')
        self.assertTrue(login_successful)

    def test_login_with_username(self):
        """Verify user can authenticate using their username."""
        login_successful = self.client.login(username='rider_john', password='Password123!')
        self.assertTrue(login_successful)

    def test_signup_duplicate_username_prevented(self):
        """Verify signup form rejects already registered usernames cleanly."""
        response = self.client.post(reverse('user_signup'), {
            'username': 'rider_john',  # already taken
            'work_email': 'another@work.com',
            'phone_number': '1234567890',
            'join_code': self.org.join_code,
            'password': 'SomePassword123!'
        })
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context['form'], 'username', 'This username is already taken. Please choose another.')

    def test_vehicle_plate_normalization(self):
        """Verify plate registration normalizes spaces, lowercase, and symbols."""
        self.client.login(username='rider_john', password='Password123!')
        response = self.client.post(reverse('add_vehicle'), {
            'plate_number': 'gj 06 kp 9999'
        })
        self.assertEqual(response.status_code, 302)
        created_vehicle = Vehicle.objects.filter(plate_number='GJ06KP9999').first()
        self.assertIsNotNone(created_vehicle)

    def test_user_dashboard_renders_vehicles_and_metrics(self):
        """Verify user dashboard displays registered vehicles and metric cards."""
        self.client.login(username='rider_john', password='Password123!')
        response = self.client.get(reverse('user_dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('vehicles', response.context)
        self.assertEqual(len(response.context['vehicles']), 1)
        self.assertContains(response, 'MH12AB1234')
        self.assertContains(response, 'Total Recorded Violations')

    def test_officer_approve_offence_sets_fine_and_duedate(self):
        """Verify officer approving an offence properly computes fine and due date."""
        offence = Offence.objects.create(
            user=self.user,
            vehicle=self.vehicle,
            offence_number=1,
            status='PENDING_REVIEW'
        )
        self.client.login(username='officer_smith', password='AdminPassword123!')
        response = self.client.post(reverse('approve_violation', kwargs={'v_type': 'offence', 'pk': offence.id}))
        self.assertEqual(response.status_code, 302)

        offence.refresh_from_db()
        self.assertEqual(offence.status, 'WARNING_1')
        self.assertEqual(offence.fine_amount, 0.00)
        self.assertIsNotNone(offence.due_date)
        self.assertEqual(offence.reviewed_by, self.officer)

    def test_temporal_voting_resolves_noisy_plate_readings(self):
        """Verify temporal voting reconstructs the true plate from noisy OCR samples."""
        from violations.cv_engine import perform_temporal_voting
        samples = ['QJ06EJP2989', 'GJ06JP2989', 'GJ06P2989', 'GJ06JP2989', 'GB06UP2989']
        resolved = perform_temporal_voting(samples)
        self.assertEqual(resolved, 'GJ06JP2989')

    def test_duplicate_offence_suppression_within_cooldown(self):
        """Verify process_violation suppresses duplicate writes for the same vehicle."""
        from violations.services import process_violation
        first = process_violation(self.vehicle)
        second = process_violation(self.vehicle)
        self.assertEqual(first.id, second.id)
        self.assertEqual(Offence.objects.filter(vehicle=self.vehicle).count(), 1)

    def test_duplicate_anonymous_violation_suppression(self):
        """Verify log_anonymous_violation suppresses duplicate writes for the same plate."""
        from violations.services import log_anonymous_violation
        first = log_anonymous_violation('GJ06JP2989', None, source='Test Video')
        second = log_anonymous_violation('GJ06JP2989', None, source='Test Video')
        self.assertEqual(first.id, second.id)
        self.assertEqual(AnonymousViolation.objects.filter(plate_number='GJ06JP2989').count(), 1)

    def test_admin_signup_creates_org_and_redirects(self):
        """Verify admin registration creates an organization and redirects to officer dashboard."""
        response = self.client.post(reverse('user_signup'), {
            'signup_type': 'admin',
            'username': 'fleet_admin_new',
            'work_email': 'fleet@metro.com',
            'phone_number': '9876500000',
            'organization_name': 'Metro Logistics Fleet',
            'password': 'AdminPassword123!'
        })
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse('officer_dashboard'))
        created_org = Organization.objects.filter(name='Metro Logistics Fleet').first()
        self.assertIsNotNone(created_org)
        self.assertEqual(created_org.admin.username, 'fleet_admin_new')
        self.assertTrue(created_org.admin.is_staff)

    def test_smart_login_role_based_redirection(self):
        """Verify admin logs in to officer_dashboard while rider logs in to user_dashboard."""
        # Admin login
        admin_resp = self.client.post(reverse('user_login'), {
            'username': 'officer_smith',
            'password': 'AdminPassword123!'
        })
        self.assertEqual(admin_resp.status_code, 302)
        self.assertRedirects(admin_resp, reverse('officer_dashboard'))

        # Rider login
        rider_resp = self.client.post(reverse('user_login'), {
            'username': 'rider_john',
            'password': 'Password123!'
        })
        self.assertEqual(rider_resp.status_code, 302)
        self.assertRedirects(rider_resp, reverse('user_dashboard'))

    def test_admin_organization_isolation_on_dashboard(self):
        """Verify Admin B only sees Org B records, not Org A records."""
        # Setup Admin A and Org A
        admin_a = User.objects.create_user(username='admin_a', email='a@corp.com', password='Password123!', is_staff=True)
        org_a = Organization.objects.create(name='Alpha Corp', admin=admin_a)
        UserProfile.objects.create(user=admin_a, work_email='a@corp.com', phone_number='1111111111', organization=org_a)
        
        rider_a = User.objects.create_user(username='rider_a', email='ra@corp.com', password='Password123!')
        UserProfile.objects.create(user=rider_a, work_email='ra@corp.com', phone_number='1111111112', organization=org_a)
        veh_a = Vehicle.objects.create(user=rider_a, plate_number='MH12AA1111')
        offence_a = Offence.objects.create(user=rider_a, vehicle=veh_a, organization=org_a, offence_number=1, status='UNPAID', fine_amount=300.0)
        anon_a = AnonymousViolation.objects.create(plate_number='UNKNOWN_A', organization=org_a, status='PENDING')

        # Setup Admin B and Org B
        admin_b = User.objects.create_user(username='admin_b', email='b@corp.com', password='Password123!', is_staff=True)
        org_b = Organization.objects.create(name='Beta Logistics', admin=admin_b)
        UserProfile.objects.create(user=admin_b, work_email='b@corp.com', phone_number='2222222222', organization=org_b)
        
        rider_b = User.objects.create_user(username='rider_b', email='rb@corp.com', password='Password123!')
        UserProfile.objects.create(user=rider_b, work_email='rb@corp.com', phone_number='2222222223', organization=org_b)
        veh_b = Vehicle.objects.create(user=rider_b, plate_number='MH12BB2222')
        offence_b = Offence.objects.create(user=rider_b, vehicle=veh_b, organization=org_b, offence_number=1, status='UNPAID', fine_amount=300.0)
        anon_b = AnonymousViolation.objects.create(plate_number='UNKNOWN_B', organization=org_b, status='PENDING')

        # Log in as Admin B
        self.client.login(username='admin_b', password='Password123!')
        res_b = self.client.get(reverse('officer_dashboard'))
        self.assertEqual(res_b.status_code, 200)

        # Context inspection
        offences_b_ids = [o.id for o in res_b.context['recent_offences']]
        anons_b_ids = [a.id for a in res_b.context['recent_anons']]

        self.assertIn(offence_b.id, offences_b_ids)
        self.assertNotIn(offence_a.id, offences_b_ids)

        self.assertIn(anon_b.id, anons_b_ids)
        self.assertNotIn(anon_a.id, anons_b_ids)

        # Log in as Admin A
        self.client.login(username='admin_a', password='Password123!')
        res_a = self.client.get(reverse('officer_dashboard'))
        self.assertEqual(res_a.status_code, 200)

        offences_a_ids = [o.id for o in res_a.context['recent_offences']]
        anons_a_ids = [a.id for a in res_a.context['recent_anons']]

        self.assertIn(offence_a.id, offences_a_ids)
        self.assertNotIn(offence_b.id, offences_a_ids)

        self.assertIn(anon_a.id, anons_a_ids)
        self.assertNotIn(anon_b.id, anons_a_ids)

    def test_rider_signup_requires_valid_join_code(self):
        """Verify rider registration requires a valid organization invite code."""
        # Empty join code rejected
        res_empty = self.client.post(reverse('user_signup'), {
            'username': 'new_rider_1',
            'work_email': 'nr1@example.com',
            'phone_number': '9998887771',
            'join_code': '',
            'password': 'Password123!'
        })
        self.assertEqual(res_empty.status_code, 200)
        self.assertFormError(res_empty.context['form'], 'join_code', 'A valid Organization Invite Code is required to register.')

        # Invalid join code rejected
        res_invalid = self.client.post(reverse('user_signup'), {
            'username': 'new_rider_2',
            'work_email': 'nr2@example.com',
            'phone_number': '9998887772',
            'join_code': 'NOTEXIST',
            'password': 'Password123!'
        })
        self.assertEqual(res_invalid.status_code, 200)
        self.assertFormError(res_invalid.context['form'], 'join_code', 'No organization found with this Join Code. Please verify with your admin.')

        # Valid join code accepted and permanently binds rider
        res_valid = self.client.post(reverse('user_signup'), {
            'username': 'new_rider_ok',
            'work_email': 'nrok@example.com',
            'phone_number': '9998887773',
            'join_code': self.org.join_code,
            'password': 'Password123!'
        })
        self.assertEqual(res_valid.status_code, 302)
        created_profile = UserProfile.objects.filter(user__username='new_rider_ok').first()
        self.assertIsNotNone(created_profile)
        self.assertEqual(created_profile.organization, self.org)

    def test_vehicle_registration_binds_to_rider_organization(self):
        """Verify newly added vehicles inherit rider's organization."""
        self.client.login(username='rider_john', password='Password123!')
        res = self.client.post(reverse('add_vehicle'), {
            'plate_number': 'DL01AB9999'
        })
        self.assertEqual(res.status_code, 302)
        veh = Vehicle.objects.filter(plate_number='DL01AB9999').first()
        self.assertIsNotNone(veh)
        self.assertEqual(veh.organization, self.org)

    def test_cross_tenant_surveillance_isolation(self):
        """Verify Admin B surveillance treats Admin A's vehicles as unregistered/anonymous."""
        import numpy as np
        from violations.cv_engine import _log_violation

        # Org A has registered plate MH12AB1234 (created in setUp under self.org)
        # Create Org B with admin_b
        admin_b = User.objects.create_user(username='admin_b_surv', email='b_surv@corp.com', password='Password123!', is_staff=True)
        org_b = Organization.objects.create(name='Bravo Patrol', admin=admin_b)

        blank_frame = np.zeros((100, 100, 3), dtype=np.uint8)

        # Admin B's stream captures Org A's vehicle MH12AB1234
        # Because MH12AB1234 belongs to Org A, Admin B's engine must NOT match it as registered
        b_result = _log_violation('MH12AB1234', blank_frame, 'Bravo Stream', organization=org_b)

        self.assertIsInstance(b_result, AnonymousViolation)
        self.assertEqual(b_result.organization, org_b)
        self.assertEqual(b_result.plate_number, 'MH12AB1234')

        # Org B should have 0 registered offences
        self.assertEqual(Offence.objects.filter(organization=org_b).count(), 0)

        # Clear cooldown for plate to test Admin A
        from violations.cv_engine import PLATE_COOLDOWN_CACHE
        PLATE_COOLDOWN_CACHE.pop('MH12AB1234', None)

        # Admin A's stream captures the same plate -> Matches registered vehicle!
        a_result = _log_violation('MH12AB1234', blank_frame, 'Alpha Stream', organization=self.org)
        self.assertIsInstance(a_result, Offence)
        self.assertEqual(a_result.organization, self.org)
        self.assertEqual(a_result.vehicle.plate_number, 'MH12AB1234')

    def test_rider_cannot_switch_organization_once_bound(self):
        """Verify rider cannot switch organizations once bound."""
        # Create second org
        other_admin = User.objects.create_user(username='other_admin', email='other@admin.com', password='Password123!', is_staff=True)
        other_org = Organization.objects.create(name='Other Org', admin=other_admin)

        # rider_john is already enrolled in self.org
        self.client.login(username='rider_john', password='Password123!')
        res = self.client.post(reverse('join_organization'), {
            'join_code': other_org.join_code
        })
        # Should be redirected to user_dashboard immediately without changing org
        self.assertEqual(res.status_code, 302)
        self.assertRedirects(res, reverse('user_dashboard'))

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.organization, self.org)

    def test_sanitize_indian_plate_rivet_removal(self):
        """Verify HSRP plate mounting rivets and extra digits are stripped down to exact 10 chars."""
        from cv_engine.detector import sanitize_indian_plate

        # Extra rivet '9' after 'D' and rivet '2' in district: GJ20GND90524 -> GJ06ND0524
        self.assertEqual(sanitize_indian_plate('GJ20GND90524'), 'GJ06ND0524')
        # Extra rivet between series and 4 digits: MH12AB91234 -> MH12AB1234
        self.assertEqual(sanitize_indian_plate('MH12AB91234'), 'MH12AB1234')
        # Clean 10-character plate stays exact
        self.assertEqual(sanitize_indian_plate('GJ06ND0524'), 'GJ06ND0524')
        # Standard format enforcement: letters in state & series, digits in district & number
        self.assertEqual(sanitize_indian_plate('GJ06ND0524'), 'GJ06ND0524')

    def test_officer_can_permanently_delete_rider(self):
        """Verify officer can permanently delete a rider and their vehicles."""
        self.client.login(username='officer_smith', password='AdminPassword123!')
        rider_id = self.user.id
        plate = self.vehicle.plate_number

        # Post deletion
        res = self.client.post(reverse('delete_rider', kwargs={'user_id': rider_id}))
        self.assertEqual(res.status_code, 302)
        self.assertRedirects(res, reverse('officer_dashboard'))

        # User and vehicle must be erased
        self.assertFalse(User.objects.filter(id=rider_id).exists())
        self.assertFalse(Vehicle.objects.filter(plate_number=plate).exists())

        # Attempt to login as the deleted user
        login_res = self.client.post(reverse('user_login'), {
            'username': 'rider_john',
            'password': 'Password123!'
        })
        self.assertContains(login_res, "No account found with this username or email")

    def test_officer_cannot_delete_themselves(self):
        """Verify an officer cannot delete their own account."""
        self.client.login(username='officer_smith', password='AdminPassword123!')
        res = self.client.post(reverse('delete_rider', kwargs={'user_id': self.officer.id}))
        self.assertEqual(res.status_code, 302)
        self.assertTrue(User.objects.filter(id=self.officer.id).exists())

    def test_sanitize_plate_n_as_zero_in_digit_position(self):
        """
        Verify that 'N' in a digit position of the number portion is corrected to '0'.
        Actual plate: GJ06CD0020, OCR may read: GJ06CDN020 or GJ06CD0N20
        """
        from cv_engine.detector import sanitize_indian_plate
        # N in position 6 (first digit of number) -> should become 0
        self.assertEqual(sanitize_indian_plate('GJ06CDN020'), 'GJ06CD0020')
        # N in position 7 -> should become 0
        self.assertEqual(sanitize_indian_plate('GJ06CD0N20'), 'GJ06CD0020')
        # M in digit position -> should become 0
        self.assertEqual(sanitize_indian_plate('GJ06CDM020'), 'GJ06CD0020')

    def test_sanitize_plate_standard_digit_corrections(self):
        """
        Verify that standard digit-position character substitutions work correctly.
        """
        from cv_engine.detector import sanitize_indian_plate
        # S in digit position -> 5
        self.assertEqual(sanitize_indian_plate('GJ06CDS577'), 'GJ06CD5577')
        # O in digit position -> 0
        self.assertEqual(sanitize_indian_plate('GJ06CDO520'), 'GJ06CD0520')
        # L in digit position -> 1
        self.assertEqual(sanitize_indian_plate('GJ06CDL520'), 'GJ06CD1520')

    def test_approve_anonymous_creates_visitor_with_alias_and_auto_name(self):
        """Verify approving an anonymous violation saves AnonymousRider as Visitor #001 and remembers OCR alias."""
        anon = AnonymousViolation.objects.create(
            plate_number='GJ06KE4527',
            organization=self.org,
            status='PENDING'
        )
        self.client.login(username='officer_smith', password='AdminPassword123!')
        res = self.client.post(reverse('approve_violation', kwargs={'v_type': 'anon', 'pk': anon.id}), {
            'corrected_plate': 'GJ06KE4577',
            'visitor_name': '',
            'visitor_notes': 'Red commuter bike',
        })
        self.assertEqual(res.status_code, 302)

        anon.refresh_from_db()
        self.assertEqual(anon.status, 'APPROVED')
        self.assertEqual(anon.plate_number, 'GJ06KE4577')
        self.assertEqual(anon.raw_ocr_plate, 'GJ06KE4527')
        self.assertIsNotNone(anon.anonymous_rider)
        self.assertEqual(anon.anonymous_rider.display_name, 'Visitor #001')
        self.assertEqual(anon.anonymous_rider.canonical_plate, 'GJ06KE4577')
        self.assertIn('GJ06KE4527', anon.anonymous_rider.get_aliases())
        self.assertEqual(anon.anonymous_rider.notes, 'Red commuter bike')

    def test_similarity_matching_links_repeat_anonymous_rider_and_counts_repetitions(self):
        """Verify noisy repeat sightings match saved AnonymousRider and display repeat count in review queue."""
        from violations.services import log_anonymous_violation, get_anonymous_repetition_info

        rider = AnonymousRider.objects.create(
            organization=self.org,
            canonical_plate='GJ06KE4577',
            ocr_aliases='GJ06KE4527',
        )
        AnonymousViolation.objects.create(
            plate_number='GJ06KE4577',
            raw_ocr_plate='GJ06KE4527',
            anonymous_rider=rider,
            organization=self.org,
            status='APPROVED'
        )

        # New sighting arrives with noisy plate close to canonical plate (digit 7 -> 2)
        second = log_anonymous_violation(
            'GJ06KE4572',
            None,
            source='Gate Cam',
            cooldown_seconds=0,
            organization=self.org
        )
        self.assertEqual(second.anonymous_rider, rider)
        self.assertEqual(second.plate_number, 'GJ06KE4577')
        self.assertEqual(second.raw_ocr_plate, 'GJ06KE4572')

        rep = get_anonymous_repetition_info(second, organization=self.org)
        self.assertEqual(rep['total_count'], 2)
        self.assertEqual(rep['prior_count'], 1)
        self.assertEqual(rep['rider'], rider)

        self.client.login(username='officer_smith', password='AdminPassword123!')
        queue_res = self.client.get(reverse('review_queue'))
        self.assertEqual(queue_res.status_code, 200)
        self.assertContains(queue_res, 'Visitor #001')
        self.assertContains(queue_res, 'Repeat Rider')

    def test_retroactive_linking_and_per_org_visitor_numbering(self):
        """Verify approving one sighting retroactively links older similar sightings and numbers per org."""
        anon1 = AnonymousViolation.objects.create(plate_number='GJ06AB1117', organization=self.org, status='PENDING')
        anon2 = AnonymousViolation.objects.create(plate_number='GJ06AB1112', organization=self.org, status='PENDING')

        self.client.login(username='officer_smith', password='AdminPassword123!')
        self.client.post(reverse('approve_violation', kwargs={'v_type': 'anon', 'pk': anon2.id}), {
            'corrected_plate': 'GJ06AB1117',
            'visitor_name': '',
            'visitor_notes': '',
        })
        anon1.refresh_from_db()
        anon2.refresh_from_db()
        self.assertEqual(anon1.anonymous_rider, anon2.anonymous_rider)
        self.assertEqual(anon1.plate_number, 'GJ06AB1117')
        self.assertEqual(anon2.anonymous_rider.display_name, 'Visitor #001')
        self.assertEqual(anon2.anonymous_rider.violation_count, 2)

        # Second distinct rider in same org gets Visitor #002
        anon3 = AnonymousViolation.objects.create(plate_number='GJ06ZZ9999', organization=self.org, status='PENDING')
        self.client.post(reverse('approve_violation', kwargs={'v_type': 'anon', 'pk': anon3.id}), {
            'corrected_plate': 'GJ06ZZ9999',
        })
        anon3.refresh_from_db()
        self.assertEqual(anon3.anonymous_rider.display_name, 'Visitor #002')

        # Other organization starts independently at Visitor #001
        other_admin = User.objects.create_user(username='other_adm', email='oa@test.com', password='Password123!', is_staff=True)
        other_org = Organization.objects.create(name='Other Org Test', admin=other_admin)
        other_rider = AnonymousRider.objects.create(organization=other_org, canonical_plate='MH01AA0001')
        self.assertEqual(other_rider.display_name, 'Visitor #001')

    def test_officer_can_rename_and_delete_anonymous_rider(self):
        """Verify officer can edit Visitor name/notes and delete visitor while keeping violation logs."""
        rider = AnonymousRider.objects.create(organization=self.org, canonical_plate='GJ06CD0520')
        v = AnonymousViolation.objects.create(
            plate_number='GJ06CD0520',
            anonymous_rider=rider,
            organization=self.org,
            status='APPROVED'
        )
        self.client.login(username='officer_smith', password='AdminPassword123!')

        upd_res = self.client.post(reverse('update_anonymous_rider', kwargs={'rider_id': rider.id}), {
            'display_name': 'Swiggy Delivery Rider',
            'canonical_plate': 'GJ06CD0520',
            'notes': 'Frequent campus visitor',
        })
        self.assertEqual(upd_res.status_code, 302)
        rider.refresh_from_db()
        self.assertEqual(rider.display_name, 'Swiggy Delivery Rider')
        self.assertEqual(rider.notes, 'Frequent campus visitor')

        del_res = self.client.post(reverse('delete_anonymous_rider', kwargs={'rider_id': rider.id}))
        self.assertEqual(del_res.status_code, 302)
        self.assertFalse(AnonymousRider.objects.filter(id=rider.id).exists())
        v.refresh_from_db()
        self.assertIsNone(v.anonymous_rider)
        self.assertEqual(v.plate_number, 'GJ06CD0520')

    def test_all_records_sorted_newest_first_regardless_of_type(self):
        """Verify newest unregistered or registered violation always appears at top of All Records."""
        older_offence = Offence.objects.create(
            user=self.user,
            vehicle=self.vehicle,
            organization=self.org,
            offence_number=1,
            status='PENDING_REVIEW'
        )
        Offence.objects.filter(pk=older_offence.pk).update(created_at=timezone.now() - timedelta(minutes=10))

        newer_anon = AnonymousViolation.objects.create(
            plate_number='GJ06NEW999',
            organization=self.org,
            status='PENDING'
        )

        self.client.login(username='officer_smith', password='AdminPassword123!')
        res = self.client.get(reverse('officer_dashboard'))
        self.assertEqual(res.status_code, 200)

        unified = res.context['recent_violations']
        self.assertEqual(len(unified), 2)
        self.assertEqual(unified[0].record_type, 'anon')
        self.assertEqual(unified[0].id, newer_anon.id)
        self.assertEqual(unified[1].record_type, 'offence')
        self.assertEqual(unified[1].id, older_offence.id)

        html = res.content.decode()
        self.assertLess(html.index('GJ06NEW999'), html.index('MH12AB1234'))

    def test_hide_and_restore_dashboard_records_preserves_database(self):
        """Verify hiding single/multiple records removes them from dashboard table only, keeping DB intact."""
        off = Offence.objects.create(
            user=self.user,
            vehicle=self.vehicle,
            organization=self.org,
            offence_number=1,
            status='PENDING_REVIEW'
        )
        anon1 = AnonymousViolation.objects.create(plate_number='GJ06HIDE01', organization=self.org, status='PENDING')
        anon2 = AnonymousViolation.objects.create(plate_number='GJ06KEEP02', organization=self.org, status='PENDING')

        # Other organization record must not be affected
        other_admin = User.objects.create_user(username='other_adm2', email='oa2@test.com', password='Password123!', is_staff=True)
        other_org = Organization.objects.create(name='Other Org Hide Test', admin=other_admin)
        other_anon = AnonymousViolation.objects.create(plate_number='MH01OTHER1', organization=other_org, status='PENDING')

        self.client.login(username='officer_smith', password='AdminPassword123!')
        res = self.client.post(reverse('hide_dashboard_records'), {
            'selected_records': [f'offence:{off.id}', f'anon:{anon1.id}', f'anon:{other_anon.id}']
        })
        self.assertEqual(res.status_code, 302)

        # DB records must still exist and metrics still count them
        self.assertTrue(Offence.objects.filter(id=off.id).exists())
        self.assertTrue(AnonymousViolation.objects.filter(id=anon1.id).exists())
        other_anon.refresh_from_db()
        self.assertFalse(other_anon.hidden_from_dashboard)

        dash_res = self.client.get(reverse('officer_dashboard'))
        self.assertEqual(dash_res.context['total_today'], 3)
        self.assertEqual(dash_res.context['hidden_dashboard_count'], 2)
        visible_ids = [(r.record_type, r.id) for r in dash_res.context['recent_violations']]
        self.assertEqual(visible_ids, [('anon', anon2.id)])

        # Restore hidden records
        restore_res = self.client.post(reverse('restore_dashboard_records'))
        self.assertEqual(restore_res.status_code, 302)
        dash_after = self.client.get(reverse('officer_dashboard'))
        self.assertEqual(dash_after.context['hidden_dashboard_count'], 0)
        self.assertEqual(len(dash_after.context['recent_violations']), 3)

    def test_approved_records_show_approved_status_and_keep_review_option(self):
        """Verify approved records display Approved on dashboard and remain reviewable via review_queue."""
        off = Offence.objects.create(
            user=self.user,
            vehicle=self.vehicle,
            organization=self.org,
            offence_number=1,
            status='PENDING_REVIEW'
        )
        anon = AnonymousViolation.objects.create(
            plate_number='GJ06AP1234',
            organization=self.org,
            status='PENDING'
        )

        self.client.login(username='officer_smith', password='AdminPassword123!')
        self.client.post(reverse('approve_violation', kwargs={'v_type': 'offence', 'pk': off.id}))
        self.client.post(reverse('approve_violation', kwargs={'v_type': 'anon', 'pk': anon.id}), {
            'corrected_plate': 'GJ06AP1234',
        })

        dash_res = self.client.get(reverse('officer_dashboard'))
        self.assertEqual(dash_res.status_code, 200)
        self.assertContains(dash_res, 'Approved')
        self.assertContains(dash_res, f"?type=offence&id={off.id}")
        self.assertContains(dash_res, f"?type=anon&id={anon.id}")

        # Clicking Review on an already-approved record opens Selected Record Review
        rev_off = self.client.get(reverse('review_queue'), {'type': 'offence', 'id': off.id})
        self.assertEqual(rev_off.status_code, 200)
        self.assertContains(rev_off, 'Selected Record Review')
        self.assertContains(rev_off, 'Re-Confirm Approved')

        rev_anon = self.client.get(reverse('review_queue'), {'type': 'anon', 'id': anon.id})
        self.assertEqual(rev_anon.status_code, 200)
        self.assertContains(rev_anon, 'Selected Record Review')
        self.assertContains(rev_anon, 'Update &amp; Keep Approved')

        # Approved Records tab shows both approved items
        hist_res = self.client.get(reverse('review_queue'), {'show': 'approved'})
        self.assertEqual(hist_res.status_code, 200)
        self.assertContains(hist_res, 'GJ06AP1234')
        self.assertContains(hist_res, 'MH12AB1234')
