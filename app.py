from flask import Flask, render_template, request, session, redirect, url_for, flash
import pickle
import sqlite3
import os
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash

import requests
import json

app = Flask(__name__)
app.secret_key = os.urandom(24)

# Load the model
try:
    model = pickle.load(open("model.pkl", "rb"))
except Exception as e:
    print(f"Error loading model: {e}")
    model = None

# Initialize SQLite Database
def init_db():
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    # User table
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, 
                  username TEXT UNIQUE, 
                  password TEXT)''')
    # History table
    c.execute('''CREATE TABLE IF NOT EXISTS predictions
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  username TEXT,
                  location TEXT,
                  monsoon FLOAT,
                  deforestation FLOAT,
                  urbanization FLOAT,
                  drainage FLOAT,
                  risk_level TEXT,
                  probability FLOAT,
                  timestamp DATETIME)''')
    
    # Check if location column exists, if not add it
    try:
        c.execute("ALTER TABLE predictions ADD COLUMN location TEXT")
    except:
        pass
        
    conn.commit()
    conn.close()

init_db()

@app.route('/', methods=['GET', 'POST'])
def login():
    if 'username' in session:
        return redirect(url_for('dashboard'))
        
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        conn = sqlite3.connect('users.db')
        c = conn.cursor()
        c.execute("SELECT * FROM users WHERE username=?", (username,))
        user = c.fetchone()
        conn.close()
        
        if user and check_password_hash(user[2], password):
            session['username'] = username
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid username or password! Please try again.')
            
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if 'username' in session:
        return redirect(url_for('dashboard'))
        
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        hashed_pw = generate_password_hash(password)
        
        try:
            conn = sqlite3.connect('users.db')
            c = conn.cursor()
            c.execute("INSERT INTO users (username, password) VALUES (?, ?)", (username, hashed_pw))
            conn.commit()
            conn.close()
            flash('Registration successful! Please login.')
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash('Username already exists! Choose a different one.')
            
    return render_template('register.html')

@app.route('/logout')
def logout():
    session.pop('username', None)
    return redirect(url_for('login'))

@app.route('/dashboard')
def dashboard():
    if 'username' not in session:
        return redirect(url_for('login'))
    
    # Fetch user history
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    c.execute("SELECT risk_level, probability, timestamp, location FROM predictions WHERE username=? ORDER BY timestamp DESC LIMIT 10", (session['username'],))
    history = c.fetchall()
    conn.close()
    
    return render_template('index.html', username=session['username'], history=history)

@app.route('/api/weather')
def get_weather():
    location = request.args.get('location', 'Delhi')
    try:
        # Using wttr.in as a free weather API
        response = requests.get(f"https://wttr.in/{location}?format=j1")
        if response.status_code == 200:
            data = response.json()
            current = data['current_condition'][0]
            # Extract relevant metrics
            weather_data = {
                'temp': current['temp_C'],
                'humidity': current['humidity'],
                'rainfall': current['precipMM'],
                'desc': current['weatherDesc'][0]['value']
            }
            return json.dumps(weather_data)
    except Exception as e:
        return json.dumps({"error": str(e)}), 500
    return json.dumps({"error": "Could not fetch weather data"}), 404

@app.route('/predict', methods=['POST'])
def predict():
    if 'username' not in session:
        return redirect(url_for('login'))
        
    if not model:
        return "Model not loaded!"
        
    try:
        # Extract inputs
        location = request.form.get('location', 'Unknown')
        monsoon = float(request.form.get('MonsoonIntensity', 5.0))
        deforestation = float(request.form.get('Deforestation', 5.0))
        urbanization = float(request.form.get('Urbanization', 5.0))
        drainage = float(request.form.get('DrainageSystems', 5.0))
        
        # If rainfall data was provided through hidden field (from API)
        api_rainfall = request.form.get('api_rainfall')
        if api_rainfall:
            # Map rainfall (MM) to 0-10 scale for the model
            # Assuming 0-50mm is 0-10 intensity
            monsoon = min(10.0, float(api_rainfall) / 5.0)
        
        # Build features (order is critical based on columns.txt)
        # 1. MonsoonIntensity, 2. TopographyDrainage, 3. RiverManagement, 4. Deforestation, 5. Urbanization, 
        # 6. ClimateChange, 7. DamsQuality, 8. Siltation, 9. AgriculturalPractices, 10. Encroachments, 
        # 11. IneffectiveDisasterPreparedness, 12. DrainageSystems, 13. CoastalVulnerability, 
        # 14. Landslides, 15. Watersheds, 16. DeterioratingInfrastructure, 17. PopulationScore, 
        # 18. WetlandLoss, 19. InadequatePlanning, 20. PoliticalFactors
        
        # Heuristics for location-based defaults
        coastal_states = ['Tamil Nadu', 'Kerala', 'Andhra Pradesh', 'Odisha', 'West Bengal', 'Gujarat', 'Maharashtra', 'Goa', 'Karnataka']
        is_coastal = any(state in location for state in coastal_states)
        coastal_vuln = 8.0 if is_coastal else 2.0
        
        hilly_states = ['Himachal Pradesh', 'Uttarakhand', 'Sikkim', 'Arunachal Pradesh', 'Jammu and Kashmir']
        is_hilly = any(state in location for state in hilly_states)
        landslides = 8.0 if is_hilly else 2.0

        features = [
            monsoon,            # 1
            5.0,                # 2 Topography
            5.0,                # 3 River Mgmt
            deforestation,      # 4
            urbanization,       # 5
            6.0,                # 6 Climate Change (Set higher globally)
            5.0,                # 7 Dams
            5.0,                # 8 Siltation
            5.0,                # 9 Agri
            5.0,                # 10 Encroach
            5.0,                # 11 disaster prep
            drainage,           # 12
            coastal_vuln,       # 13
            landslides,         # 14
            5.0,                # 15 Watersheds
            5.0,                # 16 Infrastructure
            6.0,                # 17 Population (assuming urban)
            5.0,                # 18 Wetland loss
            5.0,                # 19 Inadequate planning
            5.0                 # 20 Political factors
        ]
        
        prediction = model.predict([features])[0]
        
        if prediction > 0.6:
            result = "⚠️ High Flood Risk"
            advice = "Immediate measures recommended: improve local drainage and set up early warning systems."
        elif prediction > 0.4:
            result = "⚠️ Moderate Flood Risk"
            advice = "Caution advised: check for infrastructure weaknesses and avoid new constructions in low-lying areas."
        else:
            result = "✅ Low Flood Risk"
            advice = "Conditions safe: keep regular maintenance of existing flood defenses."

        # Save to history
        conn = sqlite3.connect('users.db')
        c = conn.cursor()
        c.execute("INSERT INTO predictions (username, location, monsoon, deforestation, urbanization, drainage, risk_level, probability, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (session['username'], location, monsoon, deforestation, urbanization, drainage, result, round(prediction, 2), datetime.now().strftime("%Y-%m-%d %H:%M")))
        conn.commit()
        conn.close()

        return render_template('result.html', 
                               result=result, 
                               probability=round(prediction, 2), 
                               advice=advice,
                               location=location,
                               username=session['username'])
    except Exception as e:
        return f"An error occurred: {str(e)}"

if __name__ == "__main__":
    app.run(debug=True, port=5000)