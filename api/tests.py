from rest_framework.test import APITestCase as DRFAPITestCase
from django.urls import reverse
from shop.models import Order
from shop.models import OrderUpdate
from django.contrib.auth.models import User


class APITestCase(DRFAPITestCase):

    def test_api_products_endpoint(self):
        response = self.client.get('/api/products/')

        self.assertEqual(response.status_code, 200)

    def test_orders_api_requires_authentication(self):
        response = self.client.get('/api/orders/')

        self.assertEqual(response.status_code, 401)


    def test_user_registration(self):
        data = {
            'username': 'testuser123',
            'email': 'testuser123@gmail.com',
            'password': 'StrongTest@12345'
        }

        response = self.client.post(
            '/api/auth/register/',
            data,
            format='json'
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(
            User.objects.filter(username='testuser123').exists()
        )

    def test_user_login(self):
        User.objects.create_user(
            username='loginuser',
            email='loginuser@gmail.com',
            password='StrongTest@12345'
        )

        data = {
            'username': 'loginuser',
            'password': 'StrongTest@12345'
        }

        response = self.client.post(
            '/api/auth/login/',
            data,
            format='json'
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('access', response.data)
        self.assertIn('refresh', response.data)

    def test_invalid_login(self):
        data = {
            'username': 'wronguser',
            'password': 'WrongPassword123'
        }

        response = self.client.post(
            '/api/auth/login/',
            data,
            format='json'
        )

        self.assertEqual(response.status_code, 401)


    def test_jwt_token_refresh(self):
        user = User.objects.create_user(
            username='refreshuser',
            password='StrongTest@12345'
        )

        login_response = self.client.post(
            '/api/auth/login/',
            {
                'username': 'refreshuser',
                'password': 'StrongTest@12345'
            },
            format='json'
        )

        refresh_token = login_response.data['refresh']

        response = self.client.post(
            '/api/auth/refresh/',
            {'refresh': refresh_token},
            format='json'
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('access', response.data)

    def test_duplicate_username_registration(self):
        User.objects.create_user(
            username='existinguser',
            password='StrongTest@12345'
        )

        data = {
            'username': 'existinguser',
            'email': 'another@gmail.com',
            'password': 'AnotherStrong@12345'
        }

        response = self.client.post(
            '/api/auth/register/',
            data,
            format='json'
        )

        self.assertEqual(response.status_code, 400)

    def test_authenticated_orders_api(self):
        user = User.objects.create_user(
            username='orderuser',
            password='StrongTest@12345'
        )

        login_response = self.client.post(
            '/api/auth/login/',
            {
                'username': 'orderuser',
                'password': 'StrongTest@12345'
            },
            format='json'
        )

        access_token = login_response.data['access']

        self.client.credentials(
            HTTP_AUTHORIZATION=f'Bearer {access_token}'
        )

        response = self.client.get('/api/orders/')

        self.assertEqual(response.status_code, 200)


    def test_user_cannot_access_another_users_orders(self):
        user1 = User.objects.create_user(
            username='userone',
            password='StrongTest@12345'
        )

        user2 = User.objects.create_user(
            username='usertwo',
            password='StrongTest@12345'
        )

        Order.objects.create(
            user=user2,
            items_json='{}',
            amount=500,
            name='Test User',
            address='Test Address',
            zip_code='751001'
        )

        self.client.force_authenticate(user=user1)

        response = self.client.get('/api/orders/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 0)


    def test_user_cannot_access_another_users_order_updates(self):
        user1 = User.objects.create_user(
            username='updateuser1',
            password='StrongTest@12345'
        )

        user2 = User.objects.create_user(
            username='updateuser2',
            password='StrongTest@12345'
        )

        order = Order.objects.create(
            user=user2,
            items_json='{}',
            amount=500,
            name='Test User',
            address='Test Address',
            zip_code='751001'
        )

        OrderUpdate.objects.create(
            order_id=order.order_id,
            update_desc='Order placed successfully'
        )

        self.client.force_authenticate(user=user1)

        response = self.client.get('/api/order-updates/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 0)