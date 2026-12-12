# ShopNexa

ShopNexa is a full-stack e-commerce web application built using **Python, Django, PostgreSQL, and Django REST Framework**. It provides product browsing, shopping cart functionality, secure checkout, payment processing, order management, inventory tracking, user authentication, and REST API integration.

The project is designed to demonstrate practical backend development, database management, API development, authentication, payment integration, and deployment configuration.

## Live Demo

**Live Application:** https://shopnexa-jr1a.onrender.com/

**API Documentation:** https://shopnexa-jr1a.onrender.com/api/docs/

> Note: The application is hosted on Render's free instance. The first request after a period of inactivity may take some time to load.

## Features

### E-Commerce
- Product listing and product details
- Product categories and search
- Shopping cart and quantity management
- Stock availability and inventory validation
- Checkout and order placement
- User-specific order history
- Order cancellation and status management
- Order tracking using tracking tokens
- Product image management
- Contact functionality
- Blog section
- Django admin panel

### Authentication and User Management
- User registration and login
- Email OTP verification
- Password reset functionality
- Password change
- User profile management
- Session-based authentication

### Payment and Order Management
- Razorpay payment integration
- Payment verification
- Payment status management
- Cash on Delivery workflow
- Order cancellation
- Refund processing and refund status tracking
- Inventory deduction and restoration

### REST API
- RESTful API endpoints
- Product API
- Order API
- User registration API
- JWT authentication using Simple JWT
- Access and refresh tokens
- Protected API endpoints
- User-level order isolation
- Request validation
- OpenAPI schema generation
- Swagger UI documentation

## Technologies Used

| Category | Technologies |
|---|---|
| Programming Language | Python |
| Backend Framework | Django |
| REST API | Django REST Framework |
| Authentication | JWT, Simple JWT |
| Database | PostgreSQL |
| Frontend | HTML, CSS, JavaScript, Bootstrap |
| API Documentation | drf-spectacular, OpenAPI, Swagger UI |
| Payment Gateway | Razorpay |
| Static Files | WhiteNoise |
| Web Server | Gunicorn |
| Deployment | Render |
| Version Control | Git and GitHub |

## Project Structure

```text
Ecomwebsite/
│
├── manage.py
├── requirements.txt
├── build.sh
├── README.md
├── .gitignore
│
├── Ecomwebsite/
│   ├── settings.py
│   ├── urls.py
│   ├── asgi.py
│   └── wsgi.py
│
├── shop/
│   ├── migrations/
│   ├── templates/
│   ├── static/
│   ├── models.py
│   ├── forms.py
│   ├── admin.py
│   ├── tests.py
│   ├── urls.py
│   └── views.py
│
├── authentication/
│   ├── migrations/
│   ├── templates/
│   ├── models.py
│   ├── forms.py
│   ├── tests.py
│   ├── urls.py
│   └── views.py
│
├── api/
│   ├── migrations/
│   ├── serializers.py
│   ├── tests.py
│   ├── urls.py
│   └── views.py
│
├── blog/
│   ├── migrations/
│   ├── templates/
│   ├── static/
│   ├── models.py
│   ├── tests.py
│   ├── urls.py
│   └── views.py
│
└── media/
    └── shop/
        └── images/
```

## Installation and Local Setup

### 1. Clone the repository

```bash
git clone https://github.com/JyotiRanjan784/ShopNexa.git
```

### 2. Navigate to the project directory

```bash
cd ShopNexa
```

### 3. Create a virtual environment

```bash
python -m venv .venv
```

### 4. Activate the virtual environment

**Windows PowerShell**

```powershell
.venv\Scripts\Activate.ps1
```

**Windows Command Prompt**

```cmd
.venv\Scripts\activate
```

### 5. Install dependencies

```bash
python -m pip install -r requirements.txt
```

### 6. Configure environment variables

Create a `.env` file in the project root.

Configure the following variables with your own values:

```env
DJANGO_SECRET_KEY=your-secret-key
DJANGO_DEBUG=True
DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost

DB_NAME=your_postgresql_database
DB_USER=your_postgresql_username
DB_PASSWORD=your_postgresql_password
DB_HOST=127.0.0.1
DB_PORT=5432

RAZORPAY_KEY_ID=your_razorpay_key_id
RAZORPAY_KEY_SECRET=your_razorpay_key_secret
RAZORPAY_WEBHOOK_SECRET=your_razorpay_webhook_secret

EMAIL_HOST_USER=your_email_address
EMAIL_HOST_PASSWORD=your_email_app_password
```

Ensure PostgreSQL is installed and running, and create the database specified by `DB_NAME`.

Never commit your `.env` file or expose your credentials.

### 7. Apply database migrations

```bash
python manage.py migrate
```

### 8. Create an administrator account

```bash
python manage.py createsuperuser
```

### 9. Run the development server

```bash
python manage.py runserver
```

### 10. Open the application

**Local Application:**

```text
http://127.0.0.1:8000/
```

**Local Admin Panel:**

```text
http://127.0.0.1:8000/admin/
```

## Database Configuration

ShopNexa uses **PostgreSQL** as its database.

- Local development connects using PostgreSQL environment variables.
- Production deployment can connect using the `DATABASE_URL` environment variable.
- Django migrations manage database schema changes.
- SQLite was used in earlier development and is retained only as a local backup where applicable.

## REST API

The application provides REST API functionality through Django REST Framework.

API functionality includes:

- Product retrieval
- Product detail retrieval
- User registration
- JWT authentication
- Token refresh
- Authenticated order access
- User-specific order isolation
- API request validation

### JWT Authentication

Protected API requests require a valid JWT access token.

Example:

```http
Authorization: Bearer <access_token>
```

### API Documentation

ShopNexa uses `drf-spectacular` to generate OpenAPI documentation and provide Swagger UI.

**Live API Documentation:**

https://shopnexa-jr1a.onrender.com/api/docs/

The documentation route is configured in:

```text
Ecomwebsite/urls.py
```

For local development:

```text
http://127.0.0.1:8000/api/docs/
```

## Payment Integration

The application integrates Razorpay for online payment processing.

Payment-related functionality includes:

- Payment order creation
- Payment signature verification
- Payment status management
- Refund handling
- Order payment validation

Test payment credentials should be used during development and testing.

## Testing

The project includes automated Django tests for application functionality, APIs, authentication, and order workflows.

Run the complete test suite:

```bash
python manage.py test
```

Check the Django configuration:

```bash
python manage.py check
```

Check for missing model migrations:

```bash
python manage.py makemigrations --check --dry-run
```

## Deployment

ShopNexa is configured for deployment on **Render**.

Deployment configuration includes:

- PostgreSQL database support through `DATABASE_URL`
- Gunicorn as the application server
- WhiteNoise for static file serving
- `build.sh` for dependency installation and static file collection
- Environment-based production configuration
- Django database migrations during application startup

### Render Build Command

```bash
./build.sh
```

### Render Start Command

```bash
python manage.py migrate && gunicorn Ecomwebsite.wsgi:application --bind 0.0.0.0:$PORT
```

Production environment variables must be configured in the Render dashboard. Set `DJANGO_DEBUG=False` and configure the production domain in `DJANGO_ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`.

Uploaded media files require persistent storage or an external storage service in production.

## Security

The application uses environment variables for sensitive configuration.

Never commit:
- Django secret keys
- Database passwords
- Razorpay secret keys
- Email credentials
- API keys
- User credentials

Production deployment should use HTTPS, secure cookies, appropriate allowed hosts, and production security settings.

## Future Improvements

- Automated CI/CD pipeline
- Product reviews and ratings
- Wishlist functionality
- Advanced API filtering and pagination
- Improved monitoring and logging
- Persistent cloud media storage
- Performance optimization

## Author

**Jyoti Ranjan Barik**

GitHub: https://github.com/JyotiRanjan784
