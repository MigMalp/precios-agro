# merge_gmml.py — Backfill histórico del GMML (snapshot público de PrecioVivo) en precios.db
import json, sqlite3, datetime, unicodedata
import requests

DB = "precios.db"
URL = "https://precio-vivo.vercel.app/snapshot.json"
REGION = "LIMA"
MERCADO_DEF = "GRAN MERCADO MAYORISTA DE LIMA"

def norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return " ".join(s.split())

def main():
    print("Descargando snapshot GMML...")
    doc = requests.get(URL, timeout=60).json()
    print("Fuente:", doc.get("mercado"), "| latest:", doc.get("latestFecha"),
          "| productos:", doc.get("productCount"))
    con = sqlite3.connect(DB)
    try:
        con.execute("ALTER TABLE precios ADD COLUMN fuente TEXT DEFAULT 'agrochatea'")
    except sqlite3.OperationalError:
        pass  # la columna ya existe
    rows = con.execute("SELECT DISTINCT variedad, mercado FROM precios WHERE region=?",
                       (REGION,)).fetchall()
    mercado = rows[0][1] if rows else MERCADO_DEF
    existentes = {norm(v): v for v, m in rows}
    ahora = datetime.datetime.now(datetime.timezone.utc).isoformat()
    nuevos, unidos, puntos = [], 0, 0
    for p in doc["productos"]:
        nombre = p["nombre"]
        clave = norm(nombre)
        if clave in existentes:
            variedad = existentes[clave]; unidos += 1   # usa TU escritura de la variedad
        else:
            variedad = nombre; nuevos.append(nombre)
        for s in p["series"]:
            con.execute("""INSERT OR IGNORE INTO precios
                           (fecha,region,mercado,variedad,precio_kg,capturado_en,fuente)
                           VALUES(?,?,?,?,?,?,?)""",
                        (s["fecha"], REGION, mercado, variedad, s["precio_kg"],
                         ahora, "gmml-preciovivo"))
            puntos += 1
    con.commit()
    total = con.execute("SELECT COUNT(*), MIN(fecha), MAX(fecha) FROM precios WHERE region=?",
                        (REGION,)).fetchone()
    print(f"Variedades unidas a las tuyas: {unidos} | nuevas: {len(nuevos)} | puntos procesados: {puntos}")
    print("Nuevas variedades:", nuevos)
    print(f"LIMA en DB: {total[0]} filas, {total[1]} -> {total[2]}")
    con.close()

if __name__ == "__main__":
    main()