import csv
import io
import uuid
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session, Response
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import generate_password_hash, check_password_hash
import pymysql

app = Flask(__name__)
app.secret_key = 'farm_secret_key'  # จำเป็นสำหรับระบบแจ้งเตือน (Flash Message), Session และ CSRF
csrf = CSRFProtect(app)

_schema_checked = False


# ฟังก์ชันเชื่อมต่อฐานข้อมูล XAMPP (MySQL/MariaDB)
def get_db_connection():
    return pymysql.connect(
        host='localhost',
        user='root',
        password='',        # ค่าเริ่มต้นของ XAMPP คือค่าว่าง
        database='farm_shop_db', # เปลี่ยนชื่อตรงนี้ให้ตรงกับชื่อ DB ของคุณ
        charset='utf8mb4',
        cursorclass=pymysql.cursors.DictCursor
    )


def ensure_orders_schema(conn):
    """ตรวจสอบและสร้างตาราง users, daily_shifts พร้อมคอลัมน์ใหม่ใน orders อัตโนมัติ"""
    global _schema_checked
    if _schema_checked:
        return
    with conn.cursor() as cursor:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INT(11) NOT NULL AUTO_INCREMENT,
                username VARCHAR(50) NOT NULL,
                name VARCHAR(100) NOT NULL,
                phone VARCHAR(30) DEFAULT NULL,
                address TEXT DEFAULT NULL,
                password_hash VARCHAR(255) NOT NULL,
                role ENUM('admin','customer') NOT NULL DEFAULT 'customer',
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                UNIQUE KEY username (username),
                UNIQUE KEY phone (phone)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """)

        # สร้างบัญชี Admin ตั้งต้นให้อัตโนมัติหากยังไม่มี (รหัสผ่านเริ่มต้น: admin1234)
        cursor.execute("SELECT id FROM users WHERE role = 'admin' LIMIT 1")
        if not cursor.fetchone():
            cursor.execute(
                """
                INSERT INTO users (username, name, phone, address, password_hash, role)
                VALUES (%s, %s, NULL, NULL, %s, 'admin')
                """,
                ('admin', 'เจ้าของร้าน (Admin)', generate_password_hash('admin1234'))
            )

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS daily_shifts (
                id INT(11) NOT NULL AUTO_INCREMENT,
                opening_amount INT(11) NOT NULL DEFAULT 0,
                sales_amount INT(11) NOT NULL DEFAULT 0,
                closing_reported_amount INT(11) DEFAULT NULL,
                status ENUM('OPEN','CLOSED') NOT NULL DEFAULT 'OPEN',
                opened_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                closed_at TIMESTAMP NULL DEFAULT NULL,
                PRIMARY KEY (id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """)

        cursor.execute("SHOW COLUMNS FROM orders")
        existing = {row['Field'] for row in cursor.fetchall()}
        alters = []
        if 'receipt_code' not in existing:
            alters.append("ADD COLUMN receipt_code VARCHAR(30) DEFAULT NULL AFTER id")
        if 'shift_id' not in existing:
            alters.append("ADD COLUMN shift_id INT(11) DEFAULT NULL AFTER receipt_code")
        if 'user_id' not in existing:
            alters.append("ADD COLUMN user_id INT(11) DEFAULT NULL AFTER shift_id")
        if 'customer_name' not in existing:
            alters.append("ADD COLUMN customer_name VARCHAR(100) DEFAULT NULL AFTER total_price")
        if 'customer_phone' not in existing:
            alters.append("ADD COLUMN customer_phone VARCHAR(30) DEFAULT NULL AFTER customer_name")
        if alters:
            cursor.execute(f"ALTER TABLE orders {', '.join(alters)}")
        conn.commit()
    _schema_checked = True


@app.before_request
def init_schema_once():
    """ตรวจสอบและอัปเดตโครงสร้างฐานข้อมูลครั้งเดียวเมื่อแอปเริ่มรับคำขอแรก"""
    if _schema_checked or request.endpoint == 'static':
        return
    conn = get_db_connection()
    try:
        ensure_orders_schema(conn)
    finally:
        conn.close()


def get_open_shift(cursor):
    cursor.execute("SELECT * FROM daily_shifts WHERE status = 'OPEN' ORDER BY id DESC LIMIT 1")
    return cursor.fetchone()


def get_shift_sales(cursor, shift_id):
    cursor.execute("SELECT COALESCE(SUM(total_price), 0) AS total FROM orders WHERE shift_id = %s", (shift_id,))
    return cursor.fetchone()['total']


def generate_receipt_code():
    return f"RCP-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"


def parse_positive_int(raw_value):
    try:
        val = int(raw_value)
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


def parse_non_negative_int(raw_value):
    try:
        val = int(raw_value)
        return val if val >= 0 else None
    except (TypeError, ValueError):
        return None


def admin_required(f):
    """บังคับให้เฉพาะ Admin / เจ้าของร้านที่ยืนยันตัวตนแล้วเท่านั้นที่เข้าถึงได้"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if session.get('user_role') != 'admin':
            flash('กรุณายืนยันตัวตนในโหมดเจ้าของร้าน (Admin) ก่อนเข้าใช้งานส่วนนี้', 'warning')
            return redirect(url_for('admin_login', next=request.path))
        return f(*args, **kwargs)
    return decorated_function


def customer_required(f):
    """บังคับให้เฉพาะลูกค้าที่เข้าสู่ระบบแล้วเท่านั้นที่เข้าถึงได้"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if session.get('user_role') != 'customer' or not session.get('user_id'):
            flash('กรุณาเข้าสู่ระบบลูกค้าก่อนดูประวัติการสั่งซื้อ', 'warning')
            return redirect(url_for('customer_login', next=request.path))
        return f(*args, **kwargs)
    return decorated_function


@app.context_processor
def inject_cart_count():
    cart = session.get('cart', {})
    total_items = sum(cart.values()) if isinstance(cart, dict) else 0
    current_user = {
        'id': session.get('user_id'),
        'name': session.get('user_name'),
        'phone': session.get('user_phone'),
        'address': session.get('user_address'),
        'role': session.get('user_role'),
    } if session.get('user_id') else None
    return {
        'cart_count': len(cart),
        'cart_total_kg': total_items,
        'current_user': current_user,
    }


@app.route('/')
def index():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM farms ORDER BY id ASC")
            farms = cursor.fetchall()

            current_shift = get_open_shift(cursor)
            total_sales = get_shift_sales(cursor, current_shift['id']) if current_shift else 0
    finally:
        conn.close()

    return render_template('index.html', farms=farms, total_sales=total_sales, current_shift=current_shift)


# ==================== ระบบสมาชิกและเข้าสู่ระบบ (Auth) ====================

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = (request.form.get('name') or '').strip()
        phone = (request.form.get('phone') or '').strip()
        address = (request.form.get('address') or '').strip()
        password = request.form.get('password') or ''
        confirm_password = request.form.get('confirm_password') or ''

        if not name or not phone or not address or not password:
            flash('กรุณากรอกข้อมูลให้ครบทุกช่อง (ชื่อ, เบอร์โทร, ที่อยู่, รหัสผ่าน)', 'warning')
            return render_template('register.html', name=name, phone=phone, address=address)

        if len(password) < 4:
            flash('รหัสผ่านต้องมีความยาวอย่างน้อย 4 ตัวอักษร', 'warning')
            return render_template('register.html', name=name, phone=phone, address=address)

        if password != confirm_password:
            flash('รหัสผ่านและยืนยันรหัสผ่านไม่ตรงกัน', 'warning')
            return render_template('register.html', name=name, phone=phone, address=address)

        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM users WHERE phone = %s OR username = %s LIMIT 1",
                    (phone, phone)
                )
                if cursor.fetchone():
                    flash('เบอร์โทรศัพท์นี้ถูกใช้งานสมัครสมาชิกแล้ว กรุณาเข้าสู่ระบบ', 'warning')
                    return render_template('register.html', name=name, phone=phone, address=address)

                cursor.execute(
                    """
                    INSERT INTO users (username, name, phone, address, password_hash, role)
                    VALUES (%s, %s, %s, %s, %s, 'customer')
                    """,
                    (phone, name, phone, address, generate_password_hash(password))
                )
                conn.commit()
                new_user_id = cursor.lastrowid

            session['user_id'] = new_user_id
            session['user_name'] = name
            session['user_phone'] = phone
            session['user_address'] = address
            session['user_role'] = 'customer'
            flash(f"สมัครสมาชิกและเข้าสู่ระบบสำเร็จ! ยินดีต้อนรับคุณ {name}", 'success')
            return redirect(url_for('index'))
        except Exception:
            conn.rollback()
            flash('เกิดข้อผิดพลาดในการสมัครสมาชิก กรุณาลองใหม่อีกครั้ง', 'danger')
        finally:
            conn.close()

    return render_template('register.html')


@app.route('/customer/login', methods=['GET', 'POST'])
def customer_login():
    next_url = request.args.get('next') or request.form.get('next') or url_for('index')
    if not next_url.startswith('/') or next_url.startswith('//'):
        next_url = url_for('index')

    if request.method == 'POST':
        phone = (request.form.get('phone') or '').strip()
        password = request.form.get('password') or ''

        if not phone or not password:
            flash('กรุณากรอกเบอร์โทรศัพท์และรหัสผ่าน', 'warning')
            return render_template('customer_login.html', phone=phone, next_url=next_url)

        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM users WHERE (phone = %s OR username = %s) AND role = 'customer' LIMIT 1",
                    (phone, phone)
                )
                user = cursor.fetchone()
        finally:
            conn.close()

        if not user or not check_password_hash(user['password_hash'], password):
            flash('เบอร์โทรศัพท์หรือรหัสผ่านไม่ถูกต้อง', 'danger')
            return render_template('customer_login.html', phone=phone, next_url=next_url)

        session['user_id'] = user['id']
        session['user_name'] = user['name']
        session['user_phone'] = user['phone']
        session['user_address'] = user['address']
        session['user_role'] = 'customer'
        flash(f"เข้าสู่ระบบสำเร็จ! ยินดีต้อนรับคุณ {user['name']}", 'success')
        return redirect(next_url)

    return render_template('customer_login.html', next_url=next_url)


@app.route('/login', methods=['GET', 'POST'])
def admin_login():
    next_url = request.args.get('next') or request.form.get('next') or url_for('dashboard')
    if not next_url.startswith('/') or next_url.startswith('//'):
        next_url = url_for('dashboard')

    if request.method == 'POST':
        username = (request.form.get('username') or 'admin').strip()
        password = request.form.get('password') or ''

        if not password:
            flash('กรุณากรอกรหัสผ่านเจ้าของร้าน (Admin)', 'warning')
            return render_template('login.html', next_url=next_url, username=username)

        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM users WHERE username = %s AND role = 'admin' LIMIT 1",
                    (username,)
                )
                admin_user = cursor.fetchone()
        finally:
            conn.close()

        if not admin_user or not check_password_hash(admin_user['password_hash'], password):
            flash('รหัสผ่านโหมดเจ้าของร้านไม่ถูกต้อง', 'danger')
            return render_template('login.html', next_url=next_url, username=username)

        session['user_id'] = admin_user['id']
        session['user_name'] = admin_user['name']
        session['user_phone'] = None
        session['user_address'] = None
        session['user_role'] = 'admin'
        flash('ยืนยันตัวตนเข้าสู่โหมดเจ้าของร้าน (Admin) สำเร็จ!', 'success')
        return redirect(next_url)

    return render_template('login.html', next_url=next_url, username='admin')


@app.route('/logout')
def logout():
    for key in ('user_id', 'user_name', 'user_phone', 'user_address', 'user_role'):
        session.pop(key, None)
    flash('ออกจากระบบเรียบร้อยแล้ว', 'success')
    return redirect(url_for('index'))


# ==================== สั่งซื้อด่วน (รายการเดียว) ====================

@app.route('/order', methods=['GET'])
@app.route('/order/<int:farm_id>', methods=['GET'])
def order_page(farm_id=None):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM farms ORDER BY id ASC")
            farms = cursor.fetchall()

            selected_farm = None
            if farm_id is not None:
                selected_farm = next((f for f in farms if f['id'] == farm_id), None)
                if not selected_farm:
                    flash('ไม่พบข้อมูลสวนเกษตรกรที่เลือก', 'warning')
                    return redirect(url_for('index'))
    finally:
        conn.close()

    return render_template('order.html', farms=farms, selected_farm=selected_farm)


@app.route('/order', methods=['POST'])
def order():
    farm_id = parse_positive_int(request.form.get('farm_id'))
    if not farm_id:
        flash('กรุณาเลือกสวนเกษตรกรที่ต้องการสั่งซื้อ', 'warning')
        return redirect(url_for('order_page'))

    quantity = parse_positive_int(request.form.get('quantity'))
    if not quantity:
        flash('กรุณาระบุจำนวนกิโลกรัมที่มากกว่า 0', 'warning')
        return redirect(url_for('order_page', farm_id=farm_id))

    customer_name = (request.form.get('customer_name') or '').strip()
    customer_phone = (request.form.get('customer_phone') or '').strip()
    if not customer_name or not customer_phone:
        flash('กรุณากรอกชื่อและเบอร์โทรศัพท์ผู้สั่งซื้อ', 'warning')
        return redirect(url_for('order_page', farm_id=farm_id))

    receipt_code = generate_receipt_code()
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM farms WHERE id = %s FOR UPDATE", (farm_id,))
            farm = cursor.fetchone()

            if not farm:
                flash('ไม่พบข้อมูลสวนเกษตรกรที่เลือก', 'warning')
                return redirect(url_for('index'))

            if quantity > farm['stock']:
                flash(
                    f"ไม่สามารถสั่งซื้อได้! {farm['veg_name']} ({farm['farm_name']}) เหลือสต๊อกเพียง {farm['stock']} กก.",
                    'warning'
                )
                return redirect(url_for('order_page', farm_id=farm_id))

            total_price = farm['price'] * quantity
            cursor.execute(
                "UPDATE farms SET stock = stock - %s WHERE id = %s AND stock >= %s",
                (quantity, farm_id, quantity)
            )
            if cursor.rowcount == 0:
                conn.rollback()
                flash('สต๊อกสินค้ามีการเปลี่ยนแปลง กรุณาลองใหม่อีกครั้ง', 'warning')
                return redirect(url_for('order_page', farm_id=farm_id))

            current_shift = get_open_shift(cursor)
            shift_id = current_shift['id'] if current_shift else None
            user_id = session.get('user_id') if session.get('user_role') == 'customer' else None

            cursor.execute(
                """
                INSERT INTO orders (receipt_code, shift_id, user_id, farm_id, quantity, total_price, customer_name, customer_phone, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                """,
                (receipt_code, shift_id, user_id, farm_id, quantity, total_price, customer_name, customer_phone)
            )
            conn.commit()

            flash(f"สั่งซื้อ {farm['veg_name']} จำนวน {quantity} กก. (รวม {total_price:,} บาท) สำเร็จ!", 'success')
    except Exception:
        conn.rollback()
        flash('เกิดข้อผิดพลาดในการบันทึกคำสั่งซื้อ กรุณาลองใหม่อีกครั้ง', 'danger')
        return redirect(url_for('order_page', farm_id=farm_id))
    finally:
        conn.close()

    return redirect(url_for('receipt_page', receipt_code=receipt_code))


# ==================== ตะกร้าสินค้า (Shopping Cart) ====================

@app.route('/cart')
def cart_page():
    cart = session.get('cart', {})
    items = []
    grand_total = 0

    if cart:
        farm_ids = [int(fid) for fid in cart.keys()]
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                placeholders = ','.join(['%s'] * len(farm_ids))
                cursor.execute(f"SELECT * FROM farms WHERE id IN ({placeholders})", farm_ids)
                farms_map = {f['id']: f for f in cursor.fetchall()}

            for fid_str, qty in list(cart.items()):
                farm = farms_map.get(int(fid_str))
                if not farm:
                    continue
                subtotal = farm['price'] * qty
                grand_total += subtotal
                items.append({
                    'farm': farm,
                    'quantity': qty,
                    'subtotal': subtotal,
                    'over_stock': qty > farm['stock']
                })
        finally:
            conn.close()

    return render_template('cart.html', items=items, grand_total=grand_total)


@app.route('/cart/add', methods=['POST'])
def cart_add():
    farm_id = parse_positive_int(request.form.get('farm_id'))
    quantity = parse_positive_int(request.form.get('quantity', 1)) or 1
    next_url = request.form.get('next') or url_for('index')

    if not farm_id:
        flash('ไม่พบข้อมูลสวนเกษตรกรที่เลือก', 'warning')
        return redirect(next_url)

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM farms WHERE id = %s", (farm_id,))
            farm = cursor.fetchone()
    finally:
        conn.close()

    if not farm:
        flash('ไม่พบข้อมูลสวนเกษตรกรที่เลือก', 'warning')
        return redirect(next_url)

    cart = session.get('cart', {})
    key = str(farm_id)
    new_qty = cart.get(key, 0) + quantity

    if new_qty > farm['stock']:
        flash(
            f"ไม่สามารถเพิ่มลงตะกร้าได้! {farm['veg_name']} เหลือสต๊อกเพียง {farm['stock']} กก. (ในตะกร้ามีแล้ว {cart.get(key, 0)} กก.)",
            'warning'
        )
        return redirect(next_url)

    cart[key] = new_qty
    session['cart'] = cart
    session.modified = True
    flash(f"เพิ่ม {farm['veg_name']} จำนวน {quantity} กก. ลงตะกร้าแล้ว", 'success')
    return redirect(next_url)


@app.route('/cart/update', methods=['POST'])
def cart_update():
    farm_id = parse_positive_int(request.form.get('farm_id'))
    quantity = parse_non_negative_int(request.form.get('quantity'))

    if not farm_id or quantity is None:
        flash('จำนวนสินค้าไม่ถูกต้อง', 'warning')
        return redirect(url_for('cart_page'))

    cart = session.get('cart', {})
    key = str(farm_id)

    if quantity == 0:
        cart.pop(key, None)
        session['cart'] = cart
        session.modified = True
        flash('ลบรายการออกจากตะกร้าแล้ว', 'success')
        return redirect(url_for('cart_page'))

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT veg_name, stock FROM farms WHERE id = %s", (farm_id,))
            farm = cursor.fetchone()
    finally:
        conn.close()

    if not farm:
        cart.pop(key, None)
        session['cart'] = cart
        session.modified = True
        return redirect(url_for('cart_page'))

    if quantity > farm['stock']:
        flash(f"{farm['veg_name']} เหลือสต๊อกเพียง {farm['stock']} กก.", 'warning')
        return redirect(url_for('cart_page'))

    cart[key] = quantity
    session['cart'] = cart
    session.modified = True
    flash(f"อัปเดตจำนวน {farm['veg_name']} เป็น {quantity} กก. แล้ว", 'success')
    return redirect(url_for('cart_page'))


@app.route('/cart/remove/<int:farm_id>', methods=['POST'])
def cart_remove(farm_id):
    cart = session.get('cart', {})
    cart.pop(str(farm_id), None)
    session['cart'] = cart
    session.modified = True
    flash('ลบรายการออกจากตะกร้าแล้ว', 'success')
    return redirect(url_for('cart_page'))


@app.route('/cart/checkout', methods=['POST'])
def cart_checkout():
    cart = session.get('cart', {})
    if not cart:
        flash('ตะกร้าสินค้าของคุณว่างเปล่า', 'warning')
        return redirect(url_for('index'))

    customer_name = (request.form.get('customer_name') or '').strip()
    customer_phone = (request.form.get('customer_phone') or '').strip()
    if not customer_name or not customer_phone:
        flash('กรุณากรอกชื่อและเบอร์โทรศัพท์ผู้สั่งซื้อก่อนยืนยัน', 'warning')
        return redirect(url_for('cart_page'))

    receipt_code = generate_receipt_code()
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            farm_ids = sorted(int(fid) for fid in cart.keys())
            placeholders = ','.join(['%s'] * len(farm_ids))
            cursor.execute(
                f"SELECT * FROM farms WHERE id IN ({placeholders}) FOR UPDATE",
                farm_ids
            )
            farms_map = {f['id']: f for f in cursor.fetchall()}

            for fid_str, qty in cart.items():
                farm = farms_map.get(int(fid_str))
                if not farm:
                    conn.rollback()
                    flash('มีสินค้าบางรายการไม่พบในระบบ', 'warning')
                    return redirect(url_for('cart_page'))
                if qty <= 0 or qty > farm['stock']:
                    conn.rollback()
                    flash(
                        f"ไม่สามารถสั่งซื้อได้! {farm['veg_name']} ({farm['farm_name']}) เหลือสต๊อกเพียง {farm['stock']} กก.",
                        'warning'
                    )
                    return redirect(url_for('cart_page'))

            current_shift = get_open_shift(cursor)
            shift_id = current_shift['id'] if current_shift else None
            user_id = session.get('user_id') if session.get('user_role') == 'customer' else None

            grand_total = 0
            for fid_str, qty in cart.items():
                farm = farms_map[int(fid_str)]
                total_price = farm['price'] * qty
                grand_total += total_price

                cursor.execute(
                    "UPDATE farms SET stock = stock - %s WHERE id = %s AND stock >= %s",
                    (qty, farm['id'], qty)
                )
                cursor.execute(
                    """
                    INSERT INTO orders (receipt_code, shift_id, user_id, farm_id, quantity, total_price, customer_name, customer_phone, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                    """,
                    (receipt_code, shift_id, user_id, farm['id'], qty, total_price, customer_name, customer_phone)
                )

            conn.commit()
            session.pop('cart', None)
            session.modified = True
            flash(f"สั่งซื้อสินค้าทั้งหมดสำเร็จ! (ยอดรวม {grand_total:,} บาท)", 'success')
    except Exception:
        conn.rollback()
        flash('เกิดข้อผิดพลาดในการบันทึกคำสั่งซื้อ กรุณาลองใหม่อีกครั้ง', 'danger')
        return redirect(url_for('cart_page'))
    finally:
        conn.close()

    return redirect(url_for('receipt_page', receipt_code=receipt_code))


# ==================== ใบเสร็จรับเงิน (Receipt) ====================

@app.route('/receipt/<receipt_code>')
def receipt_page(receipt_code):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT o.id, o.receipt_code, o.quantity, o.total_price,
                       o.customer_name, o.customer_phone, o.created_at,
                       f.veg_name, f.farm_name, f.price
                FROM orders o
                JOIN farms f ON o.farm_id = f.id
                WHERE o.receipt_code = %s
                ORDER BY o.id ASC
            """, (receipt_code,))
            items = cursor.fetchall()
    finally:
        conn.close()

    if not items:
        flash('ไม่พบข้อมูลใบเสร็จที่ระบุ', 'warning')
        return redirect(url_for('index'))

    grand_total = sum(item['total_price'] for item in items)
    total_kg = sum(item['quantity'] for item in items)
    first = items[0]

    return render_template(
        'receipt.html',
        receipt_code=receipt_code,
        items=items,
        grand_total=grand_total,
        total_kg=total_kg,
        customer_name=first['customer_name'] or '-',
        customer_phone=first['customer_phone'] or '-',
        created_at=first['created_at']
    )


# ==================== ประวัติการสั่งซื้อ & ส่งออก CSV ====================

@app.route('/my-orders')
@customer_required
def my_orders():
    user_id = session.get('user_id')
    user_phone = (session.get('user_phone') or '').strip()

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            if user_phone:
                cursor.execute("""
                    SELECT o.id, o.receipt_code, o.quantity, o.total_price,
                           o.customer_name, o.customer_phone, o.created_at,
                           f.veg_name, f.farm_name, f.price
                    FROM orders o
                    JOIN farms f ON o.farm_id = f.id
                    WHERE o.user_id = %s OR (o.user_id IS NULL AND o.customer_phone = %s)
                    ORDER BY o.created_at DESC, o.id DESC
                """, (user_id, user_phone))
            else:
                cursor.execute("""
                    SELECT o.id, o.receipt_code, o.quantity, o.total_price,
                           o.customer_name, o.customer_phone, o.created_at,
                           f.veg_name, f.farm_name, f.price
                    FROM orders o
                    JOIN farms f ON o.farm_id = f.id
                    WHERE o.user_id = %s
                    ORDER BY o.created_at DESC, o.id DESC
                """, (user_id,))
            rows = cursor.fetchall()
    finally:
        conn.close()

    grouped_orders = []
    groups_map = {}
    total_spent = 0
    total_kg = 0

    for row in rows:
        key = row['receipt_code'] or f"ORDER-{row['id']}"
        if key not in groups_map:
            group = {
                'receipt_code': row['receipt_code'],
                'display_code': row['receipt_code'] or f"#{row['id']}",
                'created_at': row['created_at'],
                'customer_name': row['customer_name'] or session.get('user_name') or '-',
                'customer_phone': row['customer_phone'] or user_phone or '-',
                'items': [],
                'grand_total': 0,
                'total_kg': 0,
            }
            groups_map[key] = group
            grouped_orders.append(group)

        group = groups_map[key]
        group['items'].append(row)
        group['grand_total'] += row['total_price']
        group['total_kg'] += row['quantity']
        total_spent += row['total_price']
        total_kg += row['quantity']

    return render_template(
        'my_orders.html',
        orders=grouped_orders,
        total_orders=len(grouped_orders),
        total_spent=total_spent,
        total_kg=total_kg
    )


@app.route('/orders')
@admin_required
def orders_history():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT o.id, o.receipt_code, o.quantity, o.total_price,
                       o.customer_name, o.customer_phone, o.created_at,
                       f.veg_name, f.farm_name, f.price
                FROM orders o
                JOIN farms f ON o.farm_id = f.id
                ORDER BY o.created_at DESC, o.id DESC
            """)
            orders = cursor.fetchall()

            cursor.execute("SELECT COALESCE(SUM(total_price), 0) AS total_sales FROM orders")
            total_sales = cursor.fetchone()['total_sales']
    finally:
        conn.close()

    return render_template('orders.html', orders=orders, total_sales=total_sales)


@app.route('/export/csv')
@admin_required
def export_csv():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT o.id, o.receipt_code, o.created_at,
                       o.customer_name, o.customer_phone,
                       f.farm_name, f.veg_name, f.price,
                       o.quantity, o.total_price
                FROM orders o
                JOIN farms f ON o.farm_id = f.id
                ORDER BY o.created_at DESC, o.id DESC
            """)
            rows = cursor.fetchall()
    finally:
        conn.close()

    output = io.StringIO()
    # เพิ่ม UTF-8 BOM เพื่อให้ Microsoft Excel เปิดภาษาไทยได้ถูกต้องไม่เป็นภาษาต่างดาว
    output.write('\ufeff')
    writer = csv.writer(output)
    writer.writerow([
        'รหัสออเดอร์', 'รหัสใบเสร็จ', 'วันเวลาที่สั่งซื้อ',
        'ชื่อลูกค้า', 'เบอร์โทรศัพท์',
        'สวนเกษตรกร', 'ชนิดผัก', 'ราคาต่อ กก. (บาท)',
        'จำนวน (กก.)', 'ยอดรวม (บาท)'
    ])

    for r in rows:
        created_str = r['created_at'].strftime('%Y-%m-%d %H:%M:%S') if r['created_at'] else ''
        writer.writerow([
            r['id'],
            r['receipt_code'] or '-',
            created_str,
            r['customer_name'] or '-',
            r['customer_phone'] or '-',
            r['farm_name'],
            r['veg_name'],
            r['price'],
            r['quantity'],
            r['total_price'],
        ])

    filename = f"farm_sales_report_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        output.getvalue(),
        mimetype='text/csv; charset=utf-8',
        headers={'Content-Disposition': f'attachment; filename={filename}'}
    )


# ==================== Dashboard สรุปยอดขายแยกตามสวน ====================

@app.route('/dashboard')
@admin_required
def dashboard():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT f.id, f.farm_name, f.veg_name, f.price, f.stock,
                       COUNT(o.id) AS order_count,
                       COALESCE(SUM(o.quantity), 0) AS total_kg_sold,
                       COALESCE(SUM(o.total_price), 0) AS total_revenue
                FROM farms f
                LEFT JOIN orders o ON f.id = o.farm_id
                GROUP BY f.id, f.farm_name, f.veg_name, f.price, f.stock
                ORDER BY total_revenue DESC, f.id ASC
            """)
            farm_stats = cursor.fetchall()

            total_revenue = sum(row['total_revenue'] for row in farm_stats)
            total_kg_sold = sum(row['total_kg_sold'] for row in farm_stats)
            total_orders = sum(row['order_count'] for row in farm_stats)
    finally:
        conn.close()

    for row in farm_stats:
        row['revenue_pct'] = round((float(row['total_revenue']) / float(total_revenue)) * 100, 1) if total_revenue > 0 else 0

    return render_template(
        'dashboard.html',
        farm_stats=farm_stats,
        total_revenue=total_revenue,
        total_kg_sold=total_kg_sold,
        total_orders=total_orders
    )


# ==================== หน้าจัดการสต๊อกและสินค้า (/manage) ====================

@app.route('/manage')
@admin_required
def manage_page():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM farms ORDER BY id ASC")
            farms = cursor.fetchall()
    finally:
        conn.close()

    return render_template('manage.html', farms=farms)


@app.route('/manage/update/<int:farm_id>', methods=['POST'])
@admin_required
def manage_update(farm_id):
    farm_name = (request.form.get('farm_name') or '').strip()
    veg_name = (request.form.get('veg_name') or '').strip()
    price = parse_positive_int(request.form.get('price'))
    add_stock = parse_non_negative_int(request.form.get('add_stock', 0))
    set_stock = parse_non_negative_int(request.form.get('stock'))

    if not farm_name or not veg_name or not price or add_stock is None or set_stock is None:
        flash('กรุณากรอกข้อมูลชื่อสวน ชนิดผัก ราคา และสต๊อกให้ถูกต้อง', 'warning')
        return redirect(url_for('manage_page'))

    new_stock = set_stock + add_stock

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE farms
                SET farm_name = %s, veg_name = %s, price = %s, stock = %s
                WHERE id = %s
                """,
                (farm_name, veg_name, price, new_stock, farm_id)
            )
            conn.commit()
            if add_stock > 0:
                flash(f"อัปเดต {veg_name} และเติมสต๊อก +{add_stock} กก. (รวม {new_stock} กก.) สำเร็จ!", 'success')
            else:
                flash(f"บันทึกการแก้ไขข้อมูล {veg_name} สำเร็จ!", 'success')
    finally:
        conn.close()

    return redirect(url_for('manage_page'))


@app.route('/manage/add', methods=['POST'])
@admin_required
def manage_add():
    farm_name = (request.form.get('farm_name') or '').strip()
    veg_name = (request.form.get('veg_name') or '').strip()
    price = parse_positive_int(request.form.get('price'))
    stock = parse_non_negative_int(request.form.get('stock'))

    if not farm_name or not veg_name or not price or stock is None:
        flash('กรุณากรอกข้อมูลสวนใหม่ให้ครบถ้วนและถูกต้อง', 'warning')
        return redirect(url_for('manage_page'))

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO farms (farm_name, veg_name, price, stock) VALUES (%s, %s, %s, %s)",
                (farm_name, veg_name, price, stock)
            )
            conn.commit()
            flash(f"เพิ่มสวนใหม่ '{farm_name}' ({veg_name}) สำเร็จ!", 'success')
    finally:
        conn.close()

    return redirect(url_for('manage_page'))


# ==================== ระบบเปิด-ปิดรอบขายรายวัน (รีเซ็ตยอดขายรวม) ====================

@app.route('/shift')
@admin_required
def shift_page():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            current_shift = get_open_shift(cursor)
            current_sales = get_shift_sales(cursor, current_shift['id']) if current_shift else 0

            cursor.execute("SELECT * FROM daily_shifts ORDER BY id DESC")
            shifts = cursor.fetchall()
    finally:
        conn.close()

    return render_template(
        'shift.html',
        current_shift=current_shift,
        current_sales=current_sales,
        shifts=shifts
    )


@app.route('/shift/open', methods=['POST'])
@admin_required
def shift_open():
    opening_amount = parse_non_negative_int(request.form.get('opening_amount', 0))
    if opening_amount is None:
        flash('กรุณาระบุยอดเงินตั้งต้นเป็นตัวเลขที่ถูกต้อง (0 ขึ้นไป)', 'warning')
        return redirect(url_for('shift_page'))

    next_url = request.form.get('next') or url_for('index')
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            if get_open_shift(cursor):
                flash('มีรอบการขายที่เปิดอยู่แล้ว กรุณาปิดรอบเดิมก่อนเปิดรอบใหม่', 'warning')
                return redirect(url_for('shift_page'))

            cursor.execute(
                "INSERT INTO daily_shifts (opening_amount, status, opened_at) VALUES (%s, 'OPEN', NOW())",
                (opening_amount,)
            )
            conn.commit()
            flash(f"เปิดรอบขายวันนี้สำเร็จ! ยอดเงินตั้งต้น {opening_amount:,} บาท (ยอดขายเริ่มต้นที่ 0 บาท)", 'success')
    finally:
        conn.close()

    return redirect(next_url)


@app.route('/shift/close', methods=['POST'])
@admin_required
def shift_close():
    reported_amount = parse_non_negative_int(request.form.get('closing_reported_amount'))
    if reported_amount is None:
        flash('กรุณาระบุยอดขาย/ยอดเงินที่ขายได้วันนี้เป็นตัวเลขที่ถูกต้อง', 'warning')
        return redirect(url_for('shift_page'))

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            current_shift = get_open_shift(cursor)
            if not current_shift:
                flash('ยังไม่มีรอบการขายที่เปิดอยู่', 'warning')
                return redirect(url_for('shift_page'))

            actual_sales = get_shift_sales(cursor, current_shift['id'])
            cursor.execute(
                """
                UPDATE daily_shifts
                SET sales_amount = %s,
                    closing_reported_amount = %s,
                    status = 'CLOSED',
                    closed_at = NOW()
                WHERE id = %s
                """,
                (actual_sales, reported_amount, current_shift['id'])
            )
            conn.commit()

            diff = reported_amount - int(actual_sales)
            if diff == 0:
                diff_text = "ยอดตรงกับระบบพอดี"
            elif diff > 0:
                diff_text = f"เกินจากยอดขายในระบบ +{diff:,} บาท"
            else:
                diff_text = f"ขาดจากยอดขายในระบบ {diff:,} บาท"

            flash(
                f"ปิดรอบขายสำเร็จ! ยอดขายในระบบ {actual_sales:,} บาท | ยอดที่กรอก {reported_amount:,} บาท ({diff_text}) — รีเซ็ตยอดขายรวมหน้าหลักแล้ว",
                'success'
            )
    finally:
        conn.close()

    return redirect(url_for('shift_page'))


@app.route('/shift/delete/<int:shift_id>', methods=['POST'])
@admin_required
def shift_delete(shift_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id, status FROM daily_shifts WHERE id = %s", (shift_id,))
            shift = cursor.fetchone()
            if not shift:
                flash('ไม่พบข้อมูลรอบการขายที่ต้องการลบ', 'warning')
                return redirect(url_for('shift_page'))

            if shift['status'] != 'CLOSED':
                flash('ไม่สามารถลบรอบการขายที่กำลังเปิดอยู่ได้ กรุณาปิดรอบก่อน', 'warning')
                return redirect(url_for('shift_page'))

            # เคลียร์ shift_id ใน orders แทนการลบออเดอร์ เพื่อรักษาประวัติการขายและ Dashboard
            cursor.execute("UPDATE orders SET shift_id = NULL WHERE shift_id = %s", (shift_id,))
            cursor.execute("DELETE FROM daily_shifts WHERE id = %s AND status = 'CLOSED'", (shift_id,))
            conn.commit()
            flash(f"ลบประวัติรอบการขาย #{shift_id} เรียบร้อยแล้ว (ประวัติออเดอร์ยังคงอยู่ครบ)", 'success')
    except Exception:
        conn.rollback()
        flash('เกิดข้อผิดพลาดในการลบประวัติรอบการขาย', 'danger')
    finally:
        conn.close()

    return redirect(url_for('shift_page'))


if __name__ == '__main__':
    app.run(debug=True)
