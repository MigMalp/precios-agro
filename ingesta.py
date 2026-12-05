#!/usr/bin/env python3
# ingesta.py v4 — Precios MIDAGRI/SISAP vía API ChitChat de AgroChatea
import argparse, json, random, re, sqlite3, string, sys, time, datetime
import requests
from bs4 import BeautifulSoup

BASE = ("https://chitchat.midagri.gob.pe/api/v1/channel/chitchat/"
        "mt/AGROCHATEA_REGIONES_PROD_V1/reply")
DB, PAUSA, REINTENTOS = "precios.db", 1.8, 3
MESES = {"enero":1,"febrero":2,"marzo":3,"abril":4,"mayo":5,"junio":6,"julio":7,
         "agosto":8,"septiembre":9,"setiembre":9,"octubre":10,"noviembre":11,"diciembre":12}
PRODUCTOS = ["papa","camote","tomate","cebolla","zanahoria","limon","naranja","platano",
             "mango","palta","manzana","papaya","sandia","melon","uva","brocoli","coliflor",
             "espinaca","acelga","lechuga","pepino","vainita","arveja","haba","choclo",
             "yuca","olluco","aji","ajo","kion"]
EXTRA_LIMA = ["culantro", "perejil", "apio", "albahaca", "huacatay"]   # verificados; solo Lima

class AgroChatea:
    def __init__(self):
        self.sender = "user-" + "".join(random.choices(string.ascii_letters + string.digits, k=8))
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": "Mozilla/5.0 (ingesta-datos-publicos; contacto: PON-TU-CORREO)",
                               "Origin": "https://siea.midagri.gob.pe",
                               "Referer": "https://siea.midagri.gob.pe/"})

    def reset(self):
        self.sender = "user-" + "".join(random.choices(string.ascii_letters + string.digits, k=8))
        self.s.cookies.clear()

    def send(self, texto):
        now = datetime.datetime.now(datetime.timezone.utc)
        msg = {"id": str(int(now.timestamp()*1000)), "text": texto,
               "senderId": self.sender, "recipientId": "chitchat",
               "timestamp": now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond//1000:03d}Z"}
        for i in range(REINTENTOS):
            try:
                r = self.s.post(BASE, files={"msg": (None, json.dumps(msg, ensure_ascii=False))}, timeout=30)
                r.raise_for_status()
                time.sleep(PAUSA)
                return r.json().get("replies", [])
            except Exception as e:
                print(f"  ! '{texto}': {e} — reintento en {5*(i+1)}s", file=sys.stderr)
                time.sleep(5*(i+1))
        raise RuntimeError(f"sin respuesta para '{texto}'")

def parsear(replies):
    precios, imgs, botones, textos = [], [], [], []
    for rep in replies:
        t = rep.get("text", "")
        if t.startswith("IMAGE("):
            imgs.append(t[6:-1])
        elif "BUTTON(" in t:
            for raw in re.findall(r"BUTTON\(([^)]*)\)", t):
                label, _, valor = raw.partition(",")
                botones.append((label.strip(), (valor or label).strip()))
        elif "<table" in t:
            soup = BeautifulSoup(t, "html.parser")
            b = soup.find("b")
            mercado = b.get_text(" ", strip=True).replace("Mercado:", "").strip() if b else None
            fecha = None
            m = re.search(r"(\d{1,2})\s+de\s+([a-záéíóú]+)\s+de\s+(\d{4})", t, re.I)
            if m and m.group(2).lower() in MESES:
                fecha = f"{int(m.group(3)):04d}-{MESES[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
            for table in soup.find_all("table"):
                filas = table.find_all("tr")
                if len(filas) < 2: continue
                for tr in filas[1:]:
                    vals = [c.get_text(strip=True) for c in tr.find_all("td")]
                    if len(vals) >= 2:
                        try: precio = float(vals[1].replace(".", "").replace(",", "."))
                        except ValueError: continue
                        precios.append({"variedad": vals[0], "precio_kg": precio,
                                        "mercado": mercado, "fecha": fecha})
        else:
            textos.append(t)
    return precios, imgs, botones, textos

def descubrir_regiones(bot):
    _, _, botones, _ = parsear(bot.send("REGIONES"))
    return [v for (l, v) in botones if v.upper() not in ("LIMA", "REGIONES", "FINALIZAR")]

def consultar(bot, producto, region=None):
    for intento in range(2):
        if region:
            bot.send("REGIONES")
            reps = bot.send(region)
            txt = " ".join(r.get("text", "") for r in reps)
            if "BUTTON(" in txt or "producto" not in txt.lower():
                print(f"  · estado sucio en {region} → sesión nueva")
                bot.reset()
                continue
        else:
            bot.send("LIMA")
        precios, _, _, textos = parsear(bot.send(producto))
        if precios:
            for p in precios:
                p["region"] = (region or "LIMA").upper()
            return precios
        joined = " ".join(textos)
        if "resultados" not in joined and "¿Desea consultar" in joined:
            print(f"  · '{producto}' reseteó el bot → sesión nueva")
            bot.reset()
            continue
        print(f"  · sin datos: {producto} en {region or 'LIMA'} | {textos}")
        return []
    print(f"  ? sin datos tras reinicio: {producto} en {region or 'LIMA'}")
    return []

def init_db():
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS precios(
        fecha TEXT, region TEXT, mercado TEXT, variedad TEXT, precio_kg REAL,
        capturado_en TEXT, fuente TEXT DEFAULT 'agrochatea',
        PRIMARY KEY(fecha, region, mercado, variedad))""")
    try:
        con.execute("ALTER TABLE precios ADD COLUMN fuente TEXT DEFAULT 'agrochatea'")
    except sqlite3.OperationalError:
        pass  # DB ya migrada o recién creada con 7 columnas
    return con

def guardar(con, filas):
    ahora = datetime.datetime.now(datetime.timezone.utc).isoformat()
    con.executemany("""INSERT OR REPLACE INTO precios
        (fecha, region, mercado, variedad, precio_kg, capturado_en, fuente)
        VALUES(:fecha,:region,:mercado,:variedad,:precio_kg,:capturado_en,'agrochatea')""",
        [{**f, "capturado_en": ahora} for f in filas if f.get("fecha")])
    con.commit()

def exportar(con, ruta="snapshot.json"):
    series = {}
    for fecha, region, mercado, variedad, precio in con.execute(
            "SELECT fecha,region,mercado,variedad,precio_kg FROM precios ORDER BY fecha"):
        k = f"{region}|{mercado}|{variedad}"
        series.setdefault(k, {"region": region, "mercado": mercado, "variedad": variedad, "puntos": []})
        series[k]["puntos"].append({"fecha": fecha, "precio_kg": precio})
    doc = {"generatedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(),
           "fuente": "MIDAGRI/SISAP vía AgroChatea · cifras referenciales, no oficiales",
           "series": list(series.values())}
    json.dump(doc, open(ruta, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"Exportado {ruta}: {len(series)} series")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lima", action="store_true")
    ap.add_argument("--regiones", help="AREQUIPA,CUSCO,... o TODAS")
    ap.add_argument("--productos", help="lista separada por comas")
    ap.add_argument("--descubrir-regiones", action="store_true")
    a = ap.parse_args()
    con, bot = init_db(), AgroChatea()
    productos = [p.strip() for p in a.productos.split(",")] if a.productos else PRODUCTOS + EXTRA_LIMA
    if a.descubrir_regiones:
        print("Regiones:", descubrir_regiones(bot)); return
    if a.lima:
        for prod in productos:
            filas = consultar(bot, prod); guardar(con, filas)
            print(f"LIMA {prod}: {len(filas)} variedades")
    if a.regiones:
        regs = descubrir_regiones(bot) if a.regiones.upper() == "TODAS" else [r.strip().upper() for r in a.regiones.split(",")]
        SOLO_LIMA = {"brocoli", "coliflor", "espinaca", "acelga", "lechuga", "pepino", "kion",
                     "culantro", "perejil", "apio", "albahaca", "huacatay"}
        REGIONES_VACIAS = {"APURIMAC", "CUSCO"}
        for reg in regs:
            if reg in REGIONES_VACIAS:
                print(f"{reg}: sin datos en origen (omitido)")
                continue
            for prod in productos:
                if prod in SOLO_LIMA:
                    continue   # re-prueba 1 vez/semana por estacionalidad
                filas = consultar(bot, prod, region=reg); guardar(con, filas)
                print(f"{reg} {prod}: {len(filas)} variedades")
    if a.lima or a.regiones:
        exportar(con)

if __name__ == "__main__":
    main()