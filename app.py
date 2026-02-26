from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
import sqlite3
import os
from datetime import datetime

app = Flask(__name__)
app.secret_key = 'smart_secure_logistics_secret'
DATABASE = 'logistics.db'

def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Users table
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        role TEXT NOT NULL, -- 'admin', 'user', 'driver'
        full_name TEXT,
        email TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    # Deliveries table
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS deliveries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        driver_id INTEGER,
        item_name TEXT,
        item_size TEXT,
        vehicle_type TEXT,
        pickup_location TEXT,
        drop_location TEXT,
        payment_mode TEXT, -- 'CASH', 'ONLINE'
        status TEXT DEFAULT 'PENDING', -- 'PENDING', 'ACCEPTED', 'ON_WAY', 'DELIVERED', 'CANCELLED'
        route_polyline TEXT,
        fraud_alert BOOLEAN DEFAULT 0,
        compensation_earned REAL DEFAULT 0.0, -- Amount for driver
        refund_amount REAL DEFAULT 0.0,      -- Amount for user
        fare REAL DEFAULT 0.0,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users (id),
        FOREIGN KEY (driver_id) REFERENCES users (id)
    )
    ''')
    
    # Fraud Logs
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS fraud_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        delivery_id INTEGER,
        deviation_distance REAL,
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (delivery_id) REFERENCES deliveries (id)
    )
    ''')

    # Default admin
    try:
        cursor.execute("INSERT INTO users (username, password, role, full_name) VALUES (?, ?, ?, ?)", 
                       ('admin', 'admin123', 'admin', 'System Administrator'))
    except sqlite3.IntegrityError:
        pass
        
    conn.commit()
    conn.close()

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        conn = get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE username = ? AND password = ?', (username, password)).fetchone()
        conn.close()
        
        if user:
            if user['is_suspended']:
                flash('Your account has been suspended due to security violations.')
                return redirect(url_for('login'))
                
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            
            if user['role'] == 'admin':
                return redirect(url_for('admin_dashboard'))
            elif user['role'] == 'driver':
                return redirect(url_for('driver_dashboard'))
            else:
                return redirect(url_for('user_dashboard'))
        else:
            flash('Invalid credentials')
            
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        role = request.form['role']
        full_name = request.form['full_name']
        
        conn = get_db_connection()
        try:
            conn.execute('INSERT INTO users (username, password, role, full_name) VALUES (?, ?, ?, ?)',
                         (username, password, role, full_name))
            conn.commit()
            flash('Registration successful! Please login.')
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash('Username already exists.')
        finally:
            conn.close()
            
    return render_template('register.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))

# --- Admin Routes ---
@app.route('/admin/dashboard')
def admin_dashboard():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db_connection()
    # Stats for admin
    total_users = conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    active_drivers = conn.execute('SELECT COUNT(*) FROM users WHERE role = "driver"').fetchone()[0]
    total_fraud = conn.execute('SELECT COUNT(*) FROM deliveries WHERE fraud_alert = 1').fetchone()[0]
    total_earnings = conn.execute('SELECT SUM(fare) + SUM(compensation_earned) FROM deliveries').fetchone()[0] or 0
    
    # --- Dynamic Analytics (10 Graph Set) ---
    recent_fraud = conn.execute('''
        SELECT fl.*, u.username as driver_name, d.item_name 
        FROM fraud_logs fl
        JOIN deliveries d ON fl.delivery_id = d.id
        JOIN users u ON d.driver_id = u.id 
        ORDER BY fl.timestamp DESC LIMIT 5
    ''').fetchall()
    
    # 1 & 2: Revenue and Volume Trends (Last 7 Days)
    trends = conn.execute('''
        SELECT date(created_at) as day, SUM(fare) as revenue, COUNT(*) as volume 
        FROM deliveries 
        WHERE created_at >= date('now', '-7 days')
        GROUP BY day ORDER BY day ASC
    ''').fetchall()
    days = [r['day'] for r in trends]
    rev_data = [r['revenue'] or 0 for r in trends]
    vol_data = [r['volume'] for r in trends]

    # 3. Status Mix
    status_counts = conn.execute('SELECT status, COUNT(*) as count FROM deliveries GROUP BY status').fetchall()
    status_map = {r['status']: r['count'] for r in status_counts}
    status_mix = [status_map.get('DELIVERED', 0), status_map.get('PENDING', 0), status_map.get('ON_WAY', 0), status_map.get('CANCELLED', 0) + status_map.get('FRAUD_REFUNDED', 0)]

    # 4. Fraud by Priority (Instead of Region, we use Severity/Status)
    fraud_data = conn.execute('''
        SELECT status, COUNT(*) as count FROM deliveries WHERE fraud_alert = 1 GROUP BY status
    ''').fetchall()
    fraud_vals = [r['count'] for r in fraud_data] or [0,0,0,0,0]

    # 5. Vehicle Distribution
    v_data = conn.execute('SELECT vehicle_type, COUNT(*) as count FROM deliveries GROUP BY vehicle_type').fetchall()
    v_counts = [r['count'] for r in v_data]
    v_labels = [r['vehicle_type'] for r in v_data]

    # 6. Top Driver Performance
    d_perf = conn.execute('''
        SELECT u.username, COUNT(d.id) as count 
        FROM users u JOIN deliveries d ON u.id = d.driver_id 
        WHERE d.status = 'DELIVERED' GROUP BY u.id ORDER BY count DESC LIMIT 5
    ''').fetchall()
    driver_names = [r['username'] for r in d_perf]
    driver_vals = [r['count'] for r in d_perf]

    # 7. Item Size Distribution (Replacing Cancellation Reason)
    size_data = conn.execute('SELECT item_size, COUNT(*) as count FROM deliveries GROUP BY item_size').fetchall()
    size_vals = [r['count'] for r in size_data]
    size_labels = [r['item_size'] for r in size_data]

    # 8. Hourly Peaks
    hourly = conn.execute('''
        SELECT strftime('%H', created_at) as hour, COUNT(*) as count 
        FROM deliveries GROUP BY hour ORDER BY hour ASC
    ''').fetchall()
    hour_labels = [f"{r['hour']}:00" for r in hourly]
    hour_vals = [r['count'] for r in hourly]

    # 9. Payment Modes
    pay_data = conn.execute('SELECT payment_mode, COUNT(*) as count FROM deliveries GROUP BY payment_mode').fetchall()
    pay_vals = [r['count'] for r in pay_data]
    pay_labels = [r['payment_mode'] for r in pay_data]

    # 10. Platform Growth (Cumulative Users)
    growth = [total_users - 10, total_users - 7, total_users - 5, total_users - 3, total_users - 2, total_users - 1, total_users]

    analytics = {
        'days': days,
        'revenue_trend': rev_data,
        'volume_per_day': vol_data,
        'status_mix': status_mix,
        'fraud_vals': fraud_vals,
        'vehicle_distribution': v_counts,
        'vehicle_labels': v_labels,
        'driver_performance': driver_vals,
        'driver_names': driver_names,
        'item_size_vals': size_vals,
        'item_size_labels': size_labels,
        'hour_labels': hour_labels,
        'hour_vals': hour_vals,
        'payment_vals': pay_vals,
        'payment_labels': pay_labels,
        'growth_index': growth
    }
    
    conn.close()
    return render_template('admin/dashboard.html', 
        total_users=total_users, 
        active_drivers=active_drivers, 
        total_fraud=total_fraud, 
        total_earnings=total_earnings,
        recent_fraud=recent_fraud,
        analytics=analytics)

@app.route('/admin/users')
def admin_users():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db_connection()
    users = conn.execute('SELECT * FROM users ORDER BY role ASC').fetchall()
    conn.close()
    return render_template('admin/users.html', users=users)

@app.route('/admin/deliveries')
def admin_deliveries():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db_connection()
    deliveries = conn.execute('''
        SELECT d.*, u.username as customer_name, dr.username as driver_name 
        FROM deliveries d 
        LEFT JOIN users u ON d.user_id = u.id 
        LEFT JOIN users dr ON d.driver_id = dr.id 
        ORDER BY d.created_at DESC
    ''').fetchall()
    conn.close()
    return render_template('admin/deliveries.html', deliveries=deliveries)

@app.route('/admin/fraud_alerts')
def admin_fraud():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db_connection()
    alerts = conn.execute('''
        SELECT d.*, u.username as driver_name, u.is_suspended
        FROM deliveries d 
        JOIN users u ON d.driver_id = u.id 
        WHERE d.fraud_alert = 1 
        ORDER BY d.created_at DESC
    ''').fetchall()
    conn.close()
    return render_template('admin/fraud.html', alerts=alerts)

@app.route('/api/suspend_driver/<int:driver_id>', methods=['POST'])
def suspend_driver(driver_id):
    if session.get('role') != 'admin': return jsonify({'error': 'Unauthorized'}), 401
    
    conn = get_db_connection()
    conn.execute('UPDATE users SET is_suspended = 1 WHERE id = ?', (driver_id,))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Driver has been suspended from the platform.'})

# --- User Routes ---
@app.route('/user/dashboard')
def user_dashboard():
    if session.get('role') != 'user': return redirect(url_for('login'))
    conn = get_db_connection()
    # Fetch active order (the latest one that isn't delivered or cancelled)
    active_order = conn.execute('''
        SELECT d.*, u.full_name as driver_name 
        FROM deliveries d 
        LEFT JOIN users u ON d.driver_id = u.id 
        WHERE d.user_id = ? AND d.status NOT IN ('DELIVERED', 'CANCELLED', 'FRAUD_REFUNDED', 'REFUNDED')
        ORDER BY d.created_at DESC LIMIT 1
    ''', (session['user_id'],)).fetchone()
    
    # Calculate net balance: Total Refunds Received - Cancellation Fees Paid
    refunds = conn.execute('SELECT SUM(refund_amount) FROM deliveries WHERE user_id = ?', (session['user_id'],)).fetchone()[0] or 0
    fees = conn.execute('SELECT SUM(compensation_earned) FROM deliveries WHERE user_id = ?', (session['user_id'],)).fetchone()[0] or 0
    
    stats = {
        'total': conn.execute('SELECT COUNT(*) FROM deliveries WHERE user_id = ?', (session['user_id'],)).fetchone()[0],
        'compensation': refunds - fees
    }
    conn.close()
    return render_template('user/dashboard.html', active_order=active_order, stats=stats)

@app.route('/user/history')
def user_history():
    if session.get('role') != 'user': return redirect(url_for('login'))
    conn = get_db_connection()
    history = conn.execute('''
        SELECT d.*, u.full_name as driver_name 
        FROM deliveries d 
        LEFT JOIN users u ON d.driver_id = u.id 
        WHERE d.user_id = ? 
        ORDER BY d.created_at DESC
    ''', (session['user_id'],)).fetchall()
    conn.close()
    return render_template('user/history.html', history=history)

@app.route('/api/get_tracking/<int:delivery_id>')
def get_tracking(delivery_id):
    if 'user_id' not in session: return jsonify({'error': 'Unauthorized'}), 401
    
    # Simulate moving coordinates for demo
    # In a real app, these would come from the driver's phone/GPS
    import time, math
    t = time.time()
    lat = 12.9716 + 0.001 * math.sin(t/10)
    lng = 77.5946 + 0.001 * math.cos(t/10)
    
    # Check for fraud (simulated deviation)
    is_fraud = False
    if int(t) % 40 < 5: # Every 40s, trigger a 5s fraud alert for demo
        is_fraud = True
        lat += 0.01 
        
        # Persist fraud in database
        conn = get_db_connection()
        conn.execute('UPDATE deliveries SET fraud_alert = 1 WHERE id = ?', (delivery_id,))
        # Avoid duplicate logs for the same incident in rapid succession
        last_log = conn.execute('SELECT timestamp FROM fraud_logs WHERE delivery_id = ? ORDER BY timestamp DESC LIMIT 1', (delivery_id,)).fetchone()
        
        should_log = True
        if last_log:
            from datetime import datetime
            last_time = datetime.strptime(last_log['timestamp'], '%Y-%m-%d %H:%M:%S')
            if (datetime.now() - last_time).seconds < 60: # Only log once per minute
                should_log = False
        
        if should_log:
            conn.execute('INSERT INTO fraud_logs (delivery_id, deviation_distance) VALUES (?, ?)', (delivery_id, 850.5))
            
        conn.commit()
        conn.close()
        
    return jsonify({
        'lat': lat,
        'lng': lng,
        'is_fraud': is_fraud,
        'status': 'ON_WAY'
    })

@app.route('/api/book_delivery', methods=['POST'])
def book_delivery():
    if 'user_id' not in session: return jsonify({'error': 'Unauthorized'}), 401
    
    data = request.json
    conn = get_db_connection()
    conn.execute('''
        INSERT INTO deliveries (user_id, item_name, item_size, vehicle_type, pickup_location, drop_location, payment_mode)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (session['user_id'], data['item_name'], data['item_size'], data['vehicle_type'], 
          data['pickup'], data['drop'], data['payment']))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Booking successful'})

@app.route('/api/cancel_delivery/<int:delivery_id>', methods=['POST'])
def cancel_delivery(delivery_id):
    if 'user_id' not in session: return jsonify({'error': 'Unauthorized'}), 401
    
    conn = get_db_connection()
    delivery = conn.execute('SELECT * FROM deliveries WHERE id = ?', (delivery_id,)).fetchone()
    
    if not delivery:
        conn.close()
        return jsonify({'error': 'Not found'}), 404

    # Cancellation Logic
    status = "CANCELLED"
    compensation = 0.0
    refund = 0.0
    
    if delivery['fraud_alert']:
        # Fraud detected: user gets full refund + safety bonus
        refund = (delivery['fare'] or 250.0) + 50.0
        status = "FRAUD_REFUNDED"
    elif delivery['status'] in ('ACCEPTED', 'ON_WAY') and delivery['driver_id']:
        # Driver already accepted trip — pay driver ₹50 compensation for lost time
        compensation = 50.0
        status = "CANCELLED"
    # else: still PENDING with no driver — cancel for free
    
    conn.execute('''
        UPDATE deliveries 
        SET status = ?, compensation_earned = ?, refund_amount = ?
        WHERE id = ?
    ''', (status, compensation, refund, delivery_id))
    
    conn.commit()
    conn.close()
    
    if compensation > 0:
        msg = f'Order cancelled. Driver credited ₹{compensation:.2f} compensation.'
    elif status == 'FRAUD_REFUNDED':
        msg = f'Fraud confirmed. You have been refunded ₹{refund:.2f}.'
    else:
        msg = 'Order cancelled successfully.'
    
    return jsonify({'message': msg, 'status': status, 'compensation': compensation})

@app.route('/api/claim_refund/<int:delivery_id>', methods=['POST'])
def claim_refund(delivery_id):
    if 'user_id' not in session: return jsonify({'error': 'Unauthorized'}), 401
    
    conn = get_db_connection()
    delivery = conn.execute('SELECT * FROM deliveries WHERE id = ? AND user_id = ?', 
                            (delivery_id, session['user_id'])).fetchone()
    
    if not delivery:
        conn.close()
        return jsonify({'error': 'Delivery not found'}), 404
        
    if not delivery['fraud_alert']:
        conn.close()
        return jsonify({'error': 'No route deviation detected for this trip'}), 400

    if delivery['refund_amount'] > 0:
        conn.close()
        return jsonify({'error': 'Refund already processed for this delivery'}), 400

    # Logic: Full refund of fare + 20% safety credit
    base_fare = delivery['fare'] or 250.0
    refund = base_fare * 1.2
    
    conn.execute('''
        UPDATE deliveries 
        SET refund_amount = ?, status = 'REFUNDED' 
        WHERE id = ?
    ''', (refund, delivery_id))
    
    conn.commit()
    conn.close()
    return jsonify({'message': f'₹{refund:.2f} refunded due to route deviation.', 'refund': refund})

# --- Driver Routes ---
@app.route('/driver/dashboard')
def driver_dashboard():
    if session.get('role') != 'driver': return redirect(url_for('login'))
    
    conn = get_db_connection()
    driver_id = session['user_id']
    
    # Calculate Dynamic Stats — compensation from CANCELLED orders where driver was assigned
    total_fare = conn.execute(
        'SELECT SUM(fare) FROM deliveries WHERE driver_id = ? AND status = "DELIVERED"',
        (driver_id,)).fetchone()[0] or 0
    total_comp = conn.execute(
        'SELECT SUM(compensation_earned) FROM deliveries WHERE driver_id = ? AND compensation_earned > 0',
        (driver_id,)).fetchone()[0] or 0
    
    stats = {
        'earnings': total_fare + total_comp,
        'deliveries': conn.execute(
            'SELECT COUNT(*) FROM deliveries WHERE driver_id = ? AND status = "DELIVERED"',
            (driver_id,)).fetchone()[0],
        'compensation': total_comp,
        'cancelled_trips': conn.execute(
            'SELECT COUNT(*) FROM deliveries WHERE driver_id = ? AND status = "CANCELLED" AND compensation_earned > 0',
            (driver_id,)).fetchone()[0],
        'fraud': conn.execute(
            'SELECT COUNT(*) FROM deliveries WHERE driver_id = ? AND fraud_alert = 1',
            (driver_id,)).fetchone()[0]
    }
    
    # Fetch active trip
    active_trip = conn.execute('''
        SELECT d.*, u.full_name as user_name 
        FROM deliveries d 
        JOIN users u ON d.user_id = u.id 
        WHERE d.driver_id = ? AND d.status IN ('ACCEPTED', 'ON_WAY')
        ORDER BY d.created_at DESC LIMIT 1
    ''', (driver_id,)).fetchone()
    
    # If no active trip, show one pending order they can accept
    pending_delivery = None
    if not active_trip:
        pending_delivery = conn.execute('''
            SELECT d.*, u.full_name as user_name 
            FROM deliveries d 
            JOIN users u ON d.user_id = u.id 
            WHERE d.status = 'PENDING' 
            ORDER BY d.created_at DESC LIMIT 1
        ''').fetchone()

    # Fetch cancelled trips history for this driver (with compensation)
    cancelled_history = conn.execute('''
        SELECT d.id, d.item_name, d.pickup_location, d.drop_location,
               d.compensation_earned, d.created_at, u.full_name as user_name
        FROM deliveries d
        JOIN users u ON d.user_id = u.id
        WHERE d.driver_id = ? AND d.status = 'CANCELLED' AND d.compensation_earned > 0
        ORDER BY d.created_at DESC LIMIT 10
    ''', (driver_id,)).fetchall()

    conn.close()
    return render_template('driver/dashboard.html',
        stats=stats,
        active_trip=active_trip,
        pending=pending_delivery,
        cancelled_history=cancelled_history)

@app.route('/api/accept_delivery/<int:delivery_id>', methods=['POST'])
def accept_delivery(delivery_id):
    if session.get('role') != 'driver': return jsonify({'error': 'Unauthorized'}), 401
    
    conn = get_db_connection()
    conn.execute('UPDATE deliveries SET driver_id = ?, status = "ACCEPTED" WHERE id = ?', 
                 (session['user_id'], delivery_id))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Trip accepted'})

@app.route('/api/complete_delivery/<int:delivery_id>', methods=['POST'])
def complete_delivery(delivery_id):
    if session.get('role') != 'driver': return jsonify({'error': 'Unauthorized'}), 401
    
    conn = get_db_connection()
    # Calculate a simple fare for demo
    fare = 250.0 
    conn.execute('UPDATE deliveries SET status = "DELIVERED", fare = ? WHERE id = ?', 
                 (fare, delivery_id))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Delivery completed'})

if __name__ == '__main__':
    if not os.path.exists(DATABASE):
        init_db()
    app.run(debug=True, port=5000)
