from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import psycopg2
from psycopg2.extras import RealDictCursor
import datetime
import os
import bcrypt  # IMPORTANTE: Nueva librería para seguridad

app = Flask(__name__)
CORS(app)

# --- CONFIGURACIÓN BD ---
DB_URI = 'postgresql://neondb_owner:npg_LOQTwP86bvYc@ep-floral-meadow-ahobjrmx-pooler.c-3.us-east-1.aws.neon.tech/neondb?sslmode=require'
REPORTES_DIR = 'reportes_generados'

if not os.path.exists(REPORTES_DIR):
    os.makedirs(REPORTES_DIR)

def get_db_connection():
    try:
        conn = psycopg2.connect(DB_URI)
        return conn
    except Exception as e:
        print(f"❌ Error DB Connection: {e}")
        return None

# ==========================================
# 1. DASHBOARD GENERAL
# ==========================================
@app.route('/api/dashboard/kpis', methods=['GET'])
def get_dashboard_kpis():
    conn = get_db_connection()
    if not conn: return jsonify({"error": "No hay conexión BD"}), 500
    try:
        cur = conn.cursor()
        stats = {'abierto': 0, 'en_atencion': 0, 'espera_refaccion': 0, 'resuelto': 0}
        cur.execute("SELECT estado, COUNT(*) FROM tickets GROUP BY estado")
        rows = cur.fetchall()
        for estado, cantidad in rows:
            if estado:
                key = estado.lower().replace(' ', '_').replace('ó', 'o')
                if key in stats: stats[key] = cantidad
                elif key == 'en_atencion': stats['en_atencion'] = cantidad
                elif key == 'espera_refaccion': stats['espera_refaccion'] = cantidad
        return jsonify(stats)
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally: conn.close()

@app.route('/api/tickets', methods=['GET'])
def get_tickets_dashboard():
    conn = get_db_connection()
    if not conn: return jsonify({"error": "Error conexión BD"}), 500
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        query = """
            SELECT t.id, t.num_autobus, t.estado, t.fecha_creacion, fr.falla as falla_descripcion,
                sol.solucion as ficha_solucion, CONCAT(tec.nombre, ' ', tec.primer_apellido) as tecnico_nombre,
                c.nombre as cliente_nombre
            FROM tickets t
            LEFT JOIN falla_reportada fr ON t.id_falla_reportada = fr.id
            LEFT JOIN cliente c ON t.id_clientes = c.id
            LEFT JOIN fichas_tecnicas ft ON t.id = ft.id_ticket
            LEFT JOIN solucion sol ON ft.id_solucion = sol.id
            LEFT JOIN tecnicos tec ON ft.id_tecnico = tec.id
            ORDER BY t.fecha_creacion DESC
        """
        cur.execute(query)
        data = cur.fetchall()
        for item in data:
            if item.get('fecha_creacion'): item['fecha_creacion'] = item['fecha_creacion'].strftime('%Y-%m-%d')
            else: item['fecha_creacion'] = "---"
        return jsonify(data)
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally: conn.close()

@app.route('/api/tickets/<int:id>/estado', methods=['PUT'])
def cambiar_estado_ticket(id):
    data = request.json
    nuevo_estado = data.get('estado')
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE tickets SET estado = %s WHERE id = %s", (nuevo_estado, id))
        conn.commit()
        return jsonify({"message": "Estado actualizado"}), 200
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally: conn.close()

# ==========================================
# 2. REPORTES
# ==========================================
@app.route('/api/reportes/generar', methods=['POST'])
def generar_reporte():
    filtro = request.json
    f_ini, f_fin, tecnico = filtro.get('fecha_inicio'), filtro.get('fecha_fin'), filtro.get('tecnico')
    conn = get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        base_query = """
            SELECT ft.id, t.num_autobus, fr.falla, sol.solucion, 
                   CONCAT(tec.nombre, ' ', tec.primer_apellido) as tecnico, ft.fecha_cierre
            FROM fichas_tecnicas ft
            JOIN tickets t ON ft.id_ticket = t.id
            LEFT JOIN falla_reportada fr ON t.id_falla_reportada = fr.id
            LEFT JOIN solucion sol ON ft.id_solucion = sol.id
            LEFT JOIN tecnicos tec ON ft.id_tecnico = tec.id
            WHERE 1=1
        """
        params = []
        if f_ini: base_query += " AND ft.fecha_cierre >= %s"; params.append(f_ini)
        if f_fin: base_query += " AND ft.fecha_cierre <= %s"; params.append(f_fin)
        if tecnico and tecnico != 'Todos': base_query += " AND CONCAT(tec.nombre, ' ', tec.primer_apellido) = %s"; params.append(tecnico)
        
        cur.execute(base_query, tuple(params))
        datos = cur.fetchall()
        filename = f"Reporte_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
        filepath = os.path.join(REPORTES_DIR, filename)
        rows = ""
        for d in datos:
            fecha = d['fecha_cierre'].strftime('%Y-%m-%d') if d.get('fecha_cierre') else '-'
            sol_texto = d.get('solucion') or '---'
            rows += f"<tr><td>{d['id']}</td><td>{d['num_autobus']}</td><td>{d['falla']}</td><td>{sol_texto}</td><td>{d['tecnico']}</td><td>{fecha}</td></tr>"
        
        html_content = f"<html><head><style>body{{font-family:sans-serif;padding:20px;}}table{{width:100%;border-collapse:collapse;}}th,td{{border:1px solid #ddd;padding:8px;}}th{{background:#1a2980;color:white;}}</style></head><body><h2>Reporte</h2><table><thead><tr><th>Ficha</th><th>Bus</th><th>Falla</th><th>Solución</th><th>Técnico</th><th>Fecha</th></tr></thead><tbody>{rows}</tbody></table></body></html>"
        with open(filepath, "w", encoding="utf-8") as f: f.write(html_content)
        
        cur.execute("INSERT INTO reportes_historial (periodo_inicio, periodo_fin, tecnico_filtro, nombre_archivo, url_archivo) VALUES (%s, %s, %s, %s, %s)", (f_ini, f_fin, tecnico, filename, f"/api/reportes/download/{filename}"))
        conn.commit()
        return jsonify({"message": "OK", "url": f"/api/reportes/download/{filename}"})
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally: conn.close()

@app.route('/api/reportes', methods=['GET'])
def get_historial_reportes():
    conn = get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT * FROM reportes_historial ORDER BY id DESC")
        data = cur.fetchall()
        for d in data:
            if d.get('fecha_generacion'): d['fecha_generacion'] = d['fecha_generacion'].strftime('%Y-%m-%d %H:%M')
            if d.get('periodo_inicio'): d['periodo_inicio'] = d['periodo_inicio'].strftime('%Y-%m-%d')
            if d.get('periodo_fin'): d['periodo_fin'] = d['periodo_fin'].strftime('%Y-%m-%d')
        return jsonify(data)
    except Exception: return jsonify([])
    finally: conn.close()

@app.route('/api/reportes/download/<filename>')
def download_file(filename):
    return send_from_directory(REPORTES_DIR, filename)

# ==========================================
# 3. CATALOGOS
# ==========================================
@app.route('/api/catalogos/<tabla>', methods=['GET', 'POST'])
def gestionar_catalogos(tabla):
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    config = {'cat_elementos': {'t':'cat_elementos','c':'elemento'},'empresas': {'t':'empresas','c':'empresas'},'equipo': {'t':'equipo','c':'equipo'},  'detalle_revision': {'t':'detalle_revision','c':'descripcion'}, 'solucion': {'t':'solucion','c':'solucion'}, 'falla_reportada': {'t':'falla_reportada','c':'falla'}}
    if tabla not in config: return jsonify({"error": "Tabla no válida"}), 400
    t, c = config[tabla]['t'], config[tabla]['c']
    try:
        if request.method == 'GET':
            cur.execute(f'SELECT id, "{c}" as descripcion FROM "{t}" ORDER BY id DESC')
            return jsonify(cur.fetchall())
        elif request.method == 'POST':
            cur.execute(f'INSERT INTO "{t}" ("{c}") VALUES (%s)', (request.json.get('valor'),))
            conn.commit()
            return jsonify({"message": "Agregado"}), 201
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally: conn.close()

@app.route('/api/catalogos/<tabla>/<int:id>', methods=['DELETE'])
def eliminar_catalogo(tabla, id):
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        t_name = tabla if tabla in ['cat_elementos','detalle_revision','solucion','falla_reportada', 'equipo', 'empresas'] else None
        if t_name:
            cur.execute(f'DELETE FROM "{t_name}" WHERE id = %s', (id,))
            conn.commit()
            return jsonify({"message": "Eliminado"}), 200
        return jsonify({"error": "Tabla no encontrada"}), 400
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally: conn.close()

# ==========================================
# 4. TÉCNICOS Y CLIENTES
# ==========================================
@app.route('/api/tecnicos', methods=['GET'])
def get_tecnicos():
    conn = get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        query = "SELECT t.id, t.nombre, t.primer_apellido, t.activo, e.especialidad FROM tecnicos t LEFT JOIN especialidad e ON t.id_especialidad = e.id ORDER BY t.id"
        cur.execute(query)
        return jsonify(cur.fetchall())
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally: conn.close()

@app.route('/api/clientes', methods=['GET'])
def get_clientes():
    conn = get_db_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute("SELECT c.id, c.nombre, c.primer_apellido, c.activo, e.empresa FROM cliente c LEFT JOIN empresas e ON c.id_empresa = e.id ORDER BY c.id")
        return jsonify(cur.fetchall())
    except Exception: return jsonify([])
    finally: conn.close()

@app.route('/api/toggle/<tipo>/<int:id>', methods=['PUT'])
def toggle_estado(tipo, id):
    tabla = 'tecnicos' if tipo == 'tecnicos' else 'cliente'
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute(f"UPDATE {tabla} SET activo = NOT activo WHERE id = %s", (id,))
        conn.commit()
        return jsonify({"message": "Estado cambiado"}), 200
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally: conn.close()

# ==========================================
# 5. ADMIN DE USUARIOS (REGISTRO ENCRIPTADO)
# ==========================================
@app.route('/api/admin', methods=['GET', 'POST'])
def admin_usuarios():
    conn = get_db_connection()
    if not conn: return jsonify({"error": "No hay conexión BD"}), 500
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        if request.method == 'GET':
            cur.execute("SELECT id, nombre, primer_apellido, segundo_apellido, usuario, rol, correo, activo FROM admin ORDER BY id DESC")
            return jsonify(cur.fetchall())
        elif request.method == 'POST':
            data = request.json
            full_name = data.get('nombre', '').strip().split(' ')
            nombre_real = full_name[0]
            p_apellido = full_name[1] if len(full_name) > 1 else 'Pendiente'
            s_apellido = ' '.join(full_name[2:]) if len(full_name) > 2 else ''
            
            # --- AQUÍ ENCRIPTAMOS LA CONTRASEÑA ---
            password_plana = data.get('password')
            # Generamos el hash seguro (bcrypt)
            password_encriptada = bcrypt.hashpw(password_plana.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

            cur.execute("INSERT INTO admin (nombre, primer_apellido, segundo_apellido, correo, rol, usuario, contrasena, activo) VALUES (%s, %s, %s, %s, %s, %s, %s, TRUE)", 
                       (nombre_real, p_apellido, s_apellido, data.get('email'), data.get('rol'), data.get('username'), password_encriptada))
            conn.commit()
            return jsonify({"message": "Usuario creado"}), 201
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally: conn.close()

@app.route('/api/admin/<int:id>/estado', methods=['PUT'])
def admin_toggle_user(id):
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE admin SET activo = NOT activo WHERE id = %s", (id,))
        conn.commit()
        return jsonify({"message": "Estado cambiado"}), 200
    except Exception as e: return jsonify({"error": str(e)}), 500
    finally: conn.close()

# ==========================================
# 6. LOGIN (DESENCRIPTAR Y VERIFICAR)
# ==========================================
@app.route('/api/login', methods=['POST'])
def login():
    data = request.json
    usuario_input = data.get('username')
    password_ingresada = data.get('password')
    
    conn = get_db_connection()
    if not conn: return jsonify({"error": "No hay conexión BD"}), 500

    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # 1. Buscamos el usuario
        cur.execute("""
            SELECT id, nombre, primer_apellido, rol, contrasena
            FROM admin 
            WHERE (usuario = %s OR correo = %s) 
            AND activo = TRUE
        """, (usuario_input, usuario_input))
        
        user = cur.fetchone()
        
        if user:
            # 2. Obtenemos la contraseña encriptada de la BD
            password_almacenada = user['contrasena']
            
            # 3. Verificamos:
            # Opción A: Es un hash de bcrypt (Empieza con $2a$, $2b$, etc)
            if password_almacenada.startswith('$2'):
                if bcrypt.checkpw(password_ingresada.encode('utf-8'), password_almacenada.encode('utf-8')):
                    # ¡ÉXITO!
                    del user['contrasena'] # No enviamos la pass al frontend
                    return jsonify({"message": "Acceso concedido", "usuario": user}), 200
                else:
                    return jsonify({"error": "Contraseña incorrecta"}), 401
            
            # Opción B: Es texto plano (para usuarios viejos sin encriptar)
            elif password_almacenada == password_ingresada:
                 del user['contrasena']
                 return jsonify({"message": "Acceso concedido (Legacy)", "usuario": user}), 200
            
            else:
                return jsonify({"error": "Contraseña incorrecta"}), 401
        else:
            return jsonify({"error": "Usuario no encontrado"}), 401

    except Exception as e:
        print(f"❌ Error Login: {e}")
        return jsonify({"error": str(e)}), 500
    finally:
        conn.close()

if __name__ == '__main__':
    app.run(debug=True, port=5000)