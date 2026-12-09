# راهنمای اتصال اپ موبایل دانا شاپ

این سند مرجع اتصال جدید است؛ فایل‌های قدیمی `api-docs.html` و PDF وضعیت قبل از تغییرات امنیتی را توصیف می‌کنند.

## محدودیت واقعی امنیت

آدرس‌های استفاده‌شده در وب و اپ قابل مشاهده‌اند. CSRF مانع استخراج داده عمومی توسط کسی که سایت را باز می‌کند نیست. درخواست مستقیم بدون اعتبار پاسخ خالی 404 دارد، ولی کاربر سایت می‌تواند درخواست‌های مرورگر خودش را بررسی و تکرار کند. کلید ثابت اپ نیز قابل استخراج است؛ تنها یک مانع اولیه و قابل تعویض است و اجازه دسترسی به اطلاعات کاربران نمی‌دهد. تضمین نبود هیچ آسیب‌پذیری ممکن نیست. احراز هویت کاربر، مالکیت داده و HTTPS لایه‌های اصلی حفاظت هستند.

## تنظیم سرور

1. وابستگی‌های `requirements.txt` را نصب کنید و `.env.example` را به `.env` کپی کنید.
2. کلید Django را روی سرور بسازید: `python -c "import secrets; print(secrets.token_urlsafe(64))"`. خروجی را در `DJANGO_SECRET_KEY` قرار دهید. کلید قبلی داخل تاریخچه Git افشاشده محسوب می‌شود؛ از آن استفاده نکنید. تغییر کلید نشست‌ها و توکن‌های قبلی را نامعتبر می‌کند.
3. برای اپ کلید جدا بسازید و فقط هش آن را روی سرور نگه دارید:

```python
import secrets, hashlib
key = secrets.token_urlsafe(48)
print("APP KEY:", key)
print("SERVER HASH:", hashlib.sha256(key.encode()).hexdigest())
```

خروجی SERVER HASH را در `MOBILE_API_KEY_HASHES` بگذارید. APP KEY را از کانال امن به تیم اپ بدهید؛ در سورس وب یا مخزن ثبت نکنید. چند هش با کاما برای تعویض تدریجی کلید پشتیبانی می‌شود. حذف هش قبلی دسترسی نسخه قبلی اپ را قطع می‌کند. مقدار خالی، تمام API موبایل را می‌بندد. کلید اپ جای JWT نیست.

4. `DJANGO_ALLOWED_HOSTS`، تنظیمات پیامک، Redis و درگاه را تکمیل کنید. `DJANGO_DEBUG=false` و HTTPS در تولید الزامی است. در توسعه محلی فقط `DJANGO_DEBUG=true` قرار دهید.
5. قبل از راه‌اندازی `python manage.py migrate` اجرا کنید؛ جدول‌های blacklist توکن به آن نیاز دارند. تغییر داده لازم برای راه‌اندازی روی دیتابیس واقعی توسط این تغییرات اجرا نشده است.
6. `python manage.py check --deploy` و `python manage.py collectstatic --noinput` را در محیط آماده اجرا کنید. فایل‌های جدید JS باید جایگزین کش قبلی شوند.
7. وب‌سرور فقط static و media را از پوشه مخصوصشان سرو کند؛ ریشه پروژه، `.env`، `.git`، دیتابیس، ZIP، PDF داخلی و نسخه پشتیبان نباید از اینترنت قابل دریافت باشند. تنظیمات وب‌سرور در این مخزن موجود نیست و باید روی سرور بررسی شود.
8. Redis باید داخلی و قابل اعتماد باشد. برای مهار حملات حجیم محدودیت درخواست در reverse proxy/WAF هم تنظیم کنید. شمارنده IP از `REMOTE_ADDR` استفاده می‌کند؛ پراکسی باید IP واقعی را به شکل قابل اعتماد تنظیم کند، وگرنه کاربران یک IP مشترک خواهند داشت. هدر دلخواه X-Forwarded-For مورد اعتماد برنامه نیست. TLS را تا برنامه برقرار کنید یا HTTPS forwarding را فقط برای پراکسی مورد اعتماد پیکربندی کنید؛ برنامه به‌صورت پیش‌فرض به هدر پراکسی اعتماد نمی‌کند.
9. روزانه `python manage.py flushexpiredtokens` اجرا کنید. HSTS یک‌ساله است و در تولید فقط با HTTPS معتبر فعال شود. بررسی deployment و تست محلی جای بررسی نفوذ و بررسی پیکربندی سرور واقعی را نمی‌گیرد.

دو هشدار deployment مربوط به `SECURE_HSTS_INCLUDE_SUBDOMAINS` و `SECURE_HSTS_PRELOAD` عمداً باقی می‌مانند: مالکیت و HTTPS همه زیردامنه‌ها مشخص نیست. فقط پس از بررسی همه زیردامنه‌ها آن‌ها را فعال کنید؛ فعال‌سازی بی‌بررسی می‌تواند دسترسی زیردامنه‌ها را قطع کند.

## درخواست‌های اپ

آدرس پایه: `https://YOUR-DOMAIN/api/mobile/v1/`

همه درخواست‌ها، حتی OTP و refresh، این هدرها را دارند:

```http
X-API-Key: APP_KEY
Accept: application/json
Content-Type: application/json
```

برای اطلاعات شخصی، آدرس، checkout، سفارش و پرداخت اضافه کنید:

```http
Authorization: Bearer ACCESS_TOKEN
```

اپ native به CSRF نیاز ندارد؛ session وب در مسیر موبایل کاربر را احراز هویت نمی‌کند. JWT نیز در مسیر وب پذیرفته نمی‌شود. گواهی TLS را اعتبارسنجی کنید و بررسی آن را غیرفعال نکنید. CORS برای اپ native لازم نیست؛ این مسیر برای WebView یا JavaScript مرورگر با کلید تعبیه‌شده طراحی نشده است.

### ورود، تمدید و خروج

`POST accounts/otp/request/` با بدنه زیر کد پیامکی ارسال می‌کند:

```json
{"phone_number":"09123456789"}
```

`POST accounts/otp/verify/`:

```json
{"phone_number":"09123456789","otp":"123456"}
```

پاسخ موفق موبایل:

```json
{"access":"ACCESS_TOKEN","refresh":"REFRESH_TOKEN"}
```

کد ۲ دقیقه معتبر است؛ فاصله ارسال مجدد ۶۰ ثانیه و حداکثر خطای هر کد ۵ بار است. حساب غیرفعال یا ادمین از OTP توکن نمی‌گیرد. ورود ادمین از پنل وب و گذرواژه انجام می‌شود.

Access ده دقیقه و refresh هفت روز اعتبار دارد. در 401 فقط یک درخواست همزمان به `POST accounts/token/refresh/` با `{"refresh":"REFRESH_TOKEN"}` بفرستید. پاسخ شامل access و refresh جدید است؛ **هر دو را جایگزین کنید**. refresh قبلی باطل می‌شود. در شکست refresh به ورود برگردید و وارد حلقه تکرار نشوید.

برای خروج `POST accounts/logout/` با `{"refresh":"LATEST_REFRESH_TOKEN"}` و کلید اپ بفرستید؛ سپس توکن‌ها و کوکی‌های محلی اپ را پاک کنید. access صادرشده تا پایان ده دقیقه اعتبار دارد؛ logout فوراً آن را باطل نمی‌کند. توکن‌ها را در Android Keystore/iOS Keychain نگه دارید و در لاگ، گزارش خطا، URL یا analytics ننویسید.

### سبد، سفارش و پرداخت

سبد و مرحله checkout هنوز مبتنی بر session هستند. HTTP client اپ باید cookie jar پایدار و مشترک برای این درخواست‌ها داشته باشد و `sessionid` دریافتی را در درخواست‌های بعدی ارسال کند. JWT به‌تنهایی سبد را بازسازی نمی‌کند. با خروج یا تعویض حساب، cookie jar را پاک کنید تا سبد حساب‌ها مخلوط نشود. session کوکی در مسیر موبایل فقط حامل سبد است، نه احراز هویت کاربر.

| روش | مسیر نسبی | ورودی / دسترسی |
| --- | --- | --- |
| GET | `categories/` و `categories/{slug}/` | کلید اپ |
| GET | `colors/` | رنگ‌های فعال؛ کلید اپ |
| GET | `products/` و `products/{slug}/` | کلید اپ |
| GET/PATCH | `accounts/profile/` | JWT؛ نام و نام خانوادگی برای checkout تکمیل شود |
| GET | `cart/` | کلید اپ + cookie jar |
| POST | `cart/items/` | `product_id`, `color_id`, `quantity` |
| PATCH | `cart/items/{product_id}/` | `color_id`, `quantity` |
| DELETE | `cart/items/{product_id}/delete/?color_id={id}` | حذف یک رنگ |
| DELETE | `cart/clear/` | خالی‌کردن سبد |
| GET/POST | `addresses/` | JWT؛ ثبت یا دریافت آدرس‌های خود کاربر |
| GET/PUT/PATCH/DELETE | `addresses/{id}/` | JWT مالک |
| POST | `addresses/{id}/set-default/` | JWT مالک |
| GET/POST | `checkout/` | JWT + cookie jar؛ POST شامل `address_id`, `shipping_method` |
| POST | `orders/create/` | JWT + همان cookie jar و همان `address_id`, `shipping_method` |
| GET | `orders/` و `orders/{id}/` | JWT مالک |
| POST | `orders/{id}/cancel/` | JWT مالک؛ تابع وضعیت سفارش |
| POST | `payments/create/` | JWT؛ `{"order_id":123}` |

فیلترهای محصولات: `category`, `color`, `min_price`, `max_price`, `in_stock`, `search`, `ordering`. فهرست محصولات، دسته‌ها و رنگ‌ها با `limit` (حداکثر ۱۰۰) و `offset` صفحه‌بندی می‌شوند و پاسخ شامل `count`, `next`, `previous`, `results` است. رنگ‌ها در پاسخ محصول با `id`, `name`, `hex_code` می‌آیند.

ترتیب خرید: افزودن سبد ← تکمیل پروفایل و آدرس ← GET checkout برای روش‌های ارسال مجاز ← POST checkout ← POST orders/create ← POST payments/create. لینک `payment.payment_url` را در مرورگر سیستم باز کنید. هدر کلید اپ یا JWT را به درگاه پرداخت نفرستید. روش ارسال را از پاسخ checkout انتخاب کنید، نه مقدار ثابت دلخواه.

بازگشت درگاه همچنان `https://YOUR-DOMAIN/api/v1/payments/callback/` است و عمداً برای GET بدون کلید در دسترس می‌ماند؛ درگاه نمی‌تواند هدر اختصاصی اپ بفرستد. تأیید پرداخت سمت سرور انجام می‌شود. نتیجه HTML است و مرورگر بدون نشست وب جزئیات سفارش را نمی‌بیند. پس از برگشت به اپ، با JWT وضعیت را از `orders/{id}/` بگیرید؛ متن redirect یا پارامتر Status اثبات پرداخت نیست. deep link اختصاصی در این تغییر اضافه نشده است.

### نمونه فراخوانی

```javascript
// شبه‌کد برای HTTP client اپ؛ ذخیره امن و cookie jar باید توسط SDK فراهم شود.
const response = await http.get(baseUrl + "accounts/profile/", {
  headers: {"X-API-Key": appKey, Authorization: `Bearer ${accessToken}`}
});
```

کدهای پاسخ: 404 خالی یعنی اعتبار کانال پذیرفته نشده یا مسیر ناموجود است؛ با JWT معتبر، 404 می‌تواند به معنی نداشتن مالکیت داده باشد. 401 یعنی JWT نامعتبر/منقضی؛ 403 یعنی اجازه عملیات ندارید؛ 400 خطای ورودی؛ 429 محدودیت درخواست؛ 503 اختلال سرویس پیامک/درگاه. برای 429 به Retry-After (اگر وجود داشت) و برای پیامک به retry_after توجه کنید. POST پرداخت یا سفارش را بدون بررسی وضعیت، کورکورانه تکرار نکنید.

## اعتبارسنجی توسعه

```text
venv/Scripts/python.exe manage.py test --settings=config.test_settings --noinput
```

تنظیمات تست از دیتابیس موقت و cache حافظه‌ای استفاده می‌کند؛ production به Redis مشترک نیاز دارد. تست‌ها شامل بستن درخواست بی‌اعتبار، جداسازی نشست/JWT، ورود OTP، جلوگیری از استفاده مجدد refresh، ابطال، توکن نامعتبر و مالکیت سفارش هستند.

منابع طراحی: [احراز هویت DRF](https://www.django-rest-framework.org/api-guide/authentication/)، [دسترسی‌ها](https://www.django-rest-framework.org/api-guide/permissions/)، [محدودیت‌های throttling](https://www.django-rest-framework.org/api-guide/throttling/)، [تنظیمات Simple JWT](https://django-rest-framework-simplejwt.readthedocs.io/en/stable/settings.html).

For local development without Redis, set DJANGO_DEBUG=true and DJANGO_LOCAL_CACHE=true in .env. This in-memory cache resets on restart and is not shared across processes. Production rejects this option.
