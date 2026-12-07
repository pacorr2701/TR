#!/usr/bin/env python3
import csv
import glob
import json
import math
import os
from collections import defaultdict
from datetime import datetime

import yfinance as yf

BASE_DIR = "/home/pacorr/computer_vision/trade_republic"
PDF_DIR = os.path.join(BASE_DIR, "pdfs")
ANALYSES_DIR = os.path.join(BASE_DIR, "analyses")

ISIN_TO_TICKER = {
    "IE0002XZSHO1": ("WPEA.PA", "EUR"),
    "IE000KCS7J59": ("H4Z3.DE", "EUR"),
    "IE00B4L5Y983": ("EUNL.DE", "EUR"),
    "FR0011550193": ("ETZ.PA", "EUR"),
    "US0378331005": ("AAPL", "USD"),
    "US67066G1040": ("NVDA", "USD"),
    "US2546871060": ("DIS", "USD"),
}

MANUAL_VALUES = {
    "US74768A1043": 136.0,  # Quantinuum (non coté, valeur Trade Republic)
}


def get_eurusd_rate() -> float:
    try:
        hist = yf.Ticker("EURUSD=X").history(period="5d")
        if not hist.empty:
            return float(hist["Close"].iloc[-1])
    except Exception:
        pass
    return 1.08


def get_asset_stats(ticker: str, ccy: str, eurusd: float):
    """Returns (price_eur, annual_return, annual_vol) or None."""
    try:
        t = yf.Ticker(ticker)
        hist = t.history(period="1y")
        if hist.empty:
            return None
        closes = hist["Close"].dropna()
        last_price = float(t.fast_info.get("lastPrice") or closes.iloc[-1])
        price_eur = last_price / eurusd if ccy == "USD" else last_price
        rets = closes.pct_change().dropna()
        if len(rets) > 10:
            ann_ret = float(rets.mean() * 252)
            ann_vol = float(rets.std() * math.sqrt(252))
        else:
            ann_ret, ann_vol = 0.08, 0.18
        return price_eur, ann_ret, ann_vol
    except Exception:
        return None


def compute_past_evolution(txs: list, cash_txs: list, eurusd: float) -> list:
    """Replays transactions chronologically and values the portfolio weekly from start_date to today."""
    if not txs:
        return []
    txs_sorted = sorted(txs, key=lambda x: x["date"])
    start_date = txs_sorted[0]["date"]
    # Fetch historical prices for mapped tickers
    hist_prices = {}
    for isin, (ticker, ccy) in ISIN_TO_TICKER.items():
        try:
            h = yf.Ticker(ticker).history(start=start_date)["Close"].dropna()
            if not h.empty:
                h.index = h.index.strftime("%Y-%m-%d")
                hist_prices[isin] = (h, ccy)
        except Exception:
            pass

    # Build weekly sample dates from start_date to today
    from datetime import timedelta
    d0 = datetime.strptime(start_date, "%Y-%m-%d")
    d1 = datetime.now()
    sample_dates = []
    cur = d0
    while cur <= d1:
        sample_dates.append(cur.strftime("%Y-%m-%d"))
        cur += timedelta(days=1)
    today_str = d1.strftime("%Y-%m-%d")
    if not sample_dates or sample_dates[-1] != today_str:
        sample_dates.append(today_str)

    evolution = []
    for dt in sample_dates:
        holdings = defaultdict(lambda: {"shares": 0.0, "cost": 0.0})
        for t in txs_sorted:
            if t["date"] <= dt:
                h = holdings[t["isin"]]
                if t["type"] == "BUY":
                    h["shares"] += t["shares"]
                    h["cost"] += abs(t["amount"])
                elif t["type"] == "SELL":
                    h["shares"] += t["shares"]
                    h["cost"] -= abs(t["amount"])
        val = 0.0
        perso_in = sum(c["amount"] for c in cash_txs if c["date"] <= dt)
        for isin, h in holdings.items():
            if h["shares"] <= 1e-6:
                continue
            if isin in hist_prices:
                series, ccy = hist_prices[isin]
                avail = series[series.index <= dt]
                if not avail.empty:
                    p = float(avail.iloc[-1])
                    p_eur = p / eurusd if ccy == "USD" else p
                    val += h["shares"] * p_eur
                else:
                    val += h["cost"]
            else:
                val += h["cost"]
        evolution.append({"date": dt, "total_val": round(val, 2), "total_cost": round(perso_in, 2)})
    return evolution


def generate_dashboard(data: dict, history: list, out_html: str):
    html = f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Trade Republic — Suivi Portefeuille</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
  <style>
    :root {{ --bg:#0b0c0e; --card:#141619; --border:#23262d; --text:#f4f4f5; --muted:#8e95a2; --green:#10b981; --red:#ef4444; --blue:#38bdf8; }}
    * {{ box-sizing: border-box; font-family: 'Inter', -apple-system, BlinkMacSystemFont, system-ui, sans-serif; }}
    body {{ margin:0; padding:32px; background:var(--bg); color:var(--text); max-width:1360px; margin-inline:auto; }}
    h1 {{ margin:0 0 6px; font-size:1.75rem; font-weight:700; letter-spacing:-0.02em; }}
    h3 {{ font-size:1rem; font-weight:600; color:#e4e4e7; letter-spacing:-0.01em; }}
    .sub {{ color:var(--muted); margin-bottom:28px; font-size:0.88rem; }}
    .grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(200px, 1fr)); gap:16px; margin-bottom:24px; }}
    .card {{ background:var(--card); border:1px solid var(--border); border-radius:14px; padding:20px; transition:border-color .2s ease; }}
    .card:hover {{ border-color:#363b45; }}
    .kpi-label {{ color:var(--muted); font-size:0.78rem; text-transform:uppercase; letter-spacing:0.05em; margin-bottom:8px; }}
    .kpi-val {{ font-size:1.55rem; font-weight:700; letter-spacing:-0.02em; }}
    .pos {{ color:var(--green); }} .neg {{ color:var(--red); }}
    .charts {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(360px, 1fr)); gap:16px; margin-bottom:24px; }}
    .btn-group {{ display:flex; gap:8px; margin-bottom:12px; }}
    .btn {{ background:#1c1f24; color:var(--muted); border:1px solid var(--border); padding:6px 12px; border-radius:8px; cursor:pointer; font-size:0.8rem; font-weight:600; }}
    .btn.active, .btn:hover {{ background:#272b33; color:var(--text); border-color:#3b4252; }}
    table {{ width:100%; border-collapse:collapse; font-size:0.88rem; }}
    th, td {{ padding:12px 14px; text-align:left; border-bottom:1px solid var(--border); }}
    th {{ color:var(--muted); font-weight:600; font-size:0.78rem; text-transform:uppercase; letter-spacing:0.04em; }}
    tr:last-child td {{ border-bottom:none; }}
    tr:hover td {{ background:rgba(255,255,255,0.02); }}
    code {{ background:#1c1f24; padding:2px 6px; border-radius:6px; font-size:0.82rem; color:#cbd5e1; }}
  </style>
</head>
<body>
  <h1>Suivi Portefeuille Trade Republic</h1>
  <div class="sub">Mis à jour le {data['date']} • Taux EUR/USD : {data['eurusd']:.4f}</div>

  <div class="grid">
    <div class="card"><div class="kpi-label">Apports personnels</div><div class="kpi-val">{data['cash_injected']:.2f} €</div><div style="color:var(--green);font-size:0.75rem;margin-top:4px">+ {data['referral_bonus']:.2f} € bonus parrainage</div></div>
    <div class="card"><div class="kpi-label">Valeur actuelle</div><div class="kpi-val">{data['total_val']:.2f} €</div></div>
    <div class="card"><div class="kpi-label">Plus-value boursière</div><div class="kpi-val {'pos' if data['gross_gain']>=0 else 'neg'}">{data['gross_gain']:+.2f} €</div></div>
    <div class="card"><div class="kpi-label">Gain vs apports perso (avec bonus)</div><div class="kpi-val {'pos' if data['gain_vs_perso']>=0 else 'neg'}">{data['gain_vs_perso']:+.2f} €</div></div>
    <div class="card"><div class="kpi-label">Gain net après impôt</div><div class="kpi-val {'pos' if data['net_gain_keep_pea']>=0 else 'neg'}">{data['net_gain_keep_pea']:+.2f} €</div></div>
    <div class="card"><div class="kpi-label">Projection 1 an (neutre)</div><div class="kpi-val" style="color:var(--blue)">{data['proj_1y_neutre']:.2f} €</div></div>
  </div>

  <div class="charts">
    <div class="card"><h3 style="margin-top:0">Répartition du portefeuille</h3><canvas id="allocChart"></canvas></div>
    <div class="card">
      <h3 style="margin-top:0">Évolution réelle (sans projections)</h3>
      <div class="btn-group">
        <button class="btn active" onclick="setPeriod('all', this)">Depuis le début</button>
        <button class="btn" onclick="setPeriod('1m', this)">1 mois</button>
        <button class="btn" onclick="setPeriod('1d', this)">1 jour</button>
      </div>
      <canvas id="histChart"></canvas>
    </div>
  </div>
  <div class="card" style="margin-bottom:24px">
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;margin-bottom:12px">
      <h3 style="margin:0">Projections (+1 mois / +1 an)</h3>
      <div style="display:flex;align-items:center;gap:8px;font-size:0.85rem;color:var(--muted)">
        <label for="dcaInput">Apport mensuel (€) :</label>
        <input id="dcaInput" type="number" min="0" step="5" value="55" oninput="updateDca(this.value)" style="width:80px;background:#1c1f24;color:var(--text);border:1px solid var(--border);border-radius:8px;padding:5px 8px;font-weight:600" />
        <button class="btn" onclick="setDca(55)">55 €</button>
        <button class="btn" onclick="setDca(100)">100 €</button>
        <button class="btn" onclick="setDca(200)">200 €</button>
      </div>
    </div>
    <canvas id="projChart" style="max-height:300px"></canvas>
  </div>

  <div class="card" style="margin-bottom:24px">
    <h3 style="margin-top:0">Projections & Gains estimés (<span id="dcaLabel">55</span> €/mois)</h3>
    <table>
      <thead><tr><th>Horizon</th><th>Capital investi</th><th>Prudent</th><th>Neutre</th><th>Optimiste</th><th>Gain estimé (Neutre)</th></tr></thead>
      <tbody>
        <tr><td><strong>Dans 1 mois</strong></td><td id="c1m">{data['cost_1m']:.2f} €</td><td id="p1m_p">{data['proj_1m_prudent']:.2f} €</td><td id="p1m_n">{data['proj_1m_neutre']:.2f} €</td><td id="p1m_o">{data['proj_1m_opt']:.2f} €</td><td id="g1m" class="{'pos' if data['gain_1m_neutre']>=0 else 'neg'}">{data['gain_1m_neutre']:+.2f} €</td></tr>
        <tr><td><strong>Dans 1 an</strong></td><td id="c1y">{data['cost_1y']:.2f} €</td><td id="p1y_p">{data['proj_1y_prudent']:.2f} €</td><td id="p1y_n">{data['proj_1y_neutre']:.2f} €</td><td id="p1y_o">{data['proj_1y_opt']:.2f} €</td><td id="g1y" class="{'pos' if data['gain_1y_neutre']>=0 else 'neg'}">{data['gain_1y_neutre']:+.2f} €</td></tr>
        <tr><td><strong>Dans 2 ans</strong></td><td id="c2y">{data['cost_2y']:.2f} €</td><td id="p2y_p">{data['proj_2y_prudent']:.2f} €</td><td id="p2y_n">{data['proj_2y_neutre']:.2f} €</td><td id="p2y_o">{data['proj_2y_opt']:.2f} €</td><td id="g2y" class="{'pos' if data['gain_2y_neutre']>=0 else 'neg'}">{data['gain_2y_neutre']:+.2f} €</td></tr>
        <tr><td><strong>Dans 5 ans</strong></td><td id="c5y">{data['cost_5y']:.2f} €</td><td id="p5y_p">{data['proj_5y_prudent']:.2f} €</td><td id="p5y_n">{data['proj_5y_neutre']:.2f} €</td><td id="p5y_o">{data['proj_5y_opt']:.2f} €</td><td id="g5y" class="{'pos' if data['gain_5y_neutre']>=0 else 'neg'}">{data['gain_5y_neutre']:+.2f} €</td></tr>
        <tr><td><strong>Dans 10 ans</strong></td><td id="c10y">{data['cost_10y']:.2f} €</td><td id="p10y_p">{data['proj_10y_prudent']:.2f} €</td><td id="p10y_n">{data['proj_10y_neutre']:.2f} €</td><td id="p10y_o">{data['proj_10y_opt']:.2f} €</td><td id="g10y" class="{'pos' if data['gain_10y_neutre']>=0 else 'neg'}">{data['gain_10y_neutre']:+.2f} €</td></tr>
      </tbody>
    </table>
  </div>

  <div class="charts">
    <div class="card">
      <h3 style="margin-top:0">Exposition Enveloppe & Devises</h3>
      <p style="margin:6px 0;color:var(--muted)">CTO : <strong style="color:var(--text)">{data['cto_pct']:.1f} %</strong> &nbsp;|&nbsp; PEA : <strong style="color:var(--text)">{data['pea_pct']:.1f} %</strong></p>
      <p style="margin:6px 0;color:var(--muted)">EUR : <strong style="color:var(--text)">{data['eur_pct']:.1f} %</strong> &nbsp;|&nbsp; USD : <strong style="color:var(--text)">{data['usd_pct']:.1f} %</strong></p>
    </div>
    <div class="card">
      <h3 style="margin-top:0">Concentration & Risque</h3>
      <p style="margin:6px 0;color:var(--muted)">Plus grosse ligne : <strong style="color:{'#f59e0b' if data['top_pct']>30 else 'var(--green)'}">{data['top_name']} ({data['top_pct']:.1f} %)</strong></p>
      <p style="margin:6px 0;color:var(--muted)">{"⚠️ Concentration élevée (&gt; 30 % sur un seul actif)" if data['top_pct']>30 else "✅ Diversification correcte"}</p>
    </div>
  </div>

  <div class="card" style="margin-bottom:24px">
    <h3 style="margin-top:0">Pistes d'optimisation & Actifs complémentaires <span style="color:var(--muted);font-size:0.78rem;font-weight:400">(à titre informatif, hors conseil financier)</span></h3>
    <ul style="margin:8px 0 0;padding-left:18px;color:var(--muted);line-height:1.6;font-size:0.88rem">
      <li><strong style="color:var(--text)">Prioriser le PEA ({data['pea_pct']:.1f} % actuellement)</strong> : privilégier des ETF éligibles PEA plutôt que le CTO pour réduire l'impôt à 17,2 % après 5 ans (vs 30 % sur CTO).</li>
      <li><strong style="color:var(--text)">ETF S&amp;P 500 PEA (ex. BNP Paribas Easy S&amp;P 500 / Amundi PEA S&amp;P 500)</strong> : pour capter la croissance US avec la fiscalité du PEA.</li>
      <li><strong style="color:var(--text)">ETF Marchés Émergents PEA (ex. Amundi PEA MSCI Emerging Markets)</strong> : pour diversifier hors US/Europe (Asie, Inde, Taïwan).</li>
      <li><strong style="color:var(--text)">Valeur défensive PEA (ex. Air Liquide)</strong> : pour amortir la volatilité de NVIDIA et Quantinuum.</li>
    </ul>
  </div>

  <div class="card">
    <h3 style="margin-top:0">Détail des positions</h3>
    <table>
      <thead><tr><th>Compte</th><th>Actif</th><th>ISIN</th><th>Quantité</th><th>Coût net</th><th>Valeur</th><th>Plus-value</th><th>Perf.</th></tr></thead>
      <tbody>
        {"".join(f"<tr><td>{p['account']}</td><td>{p['name']}</td><td><code>{p['isin']}</code></td><td>{p['qty']:.4f}</td><td>{p['cost']:.2f} €</td><td>{p['val']:.2f} €</td><td class='{'pos' if p['gain']>=0 else 'neg'}'>{p['gain']:+.2f} €</td><td class='{'pos' if p['pct']>=0 else 'neg'}'>{p['pct']:+.1f} %</td></tr>" for p in data['positions'])}
      </tbody>
    </table>
  </div>

  <script>
    const positions = {json.dumps(data['positions'])};
    const historyData = {json.dumps(history)};
    new Chart(document.getElementById('allocChart'), {{
      type: 'doughnut',
      data: {{
        labels: positions.map(p => p.name + ' (' + p.account + ')'),
        datasets: [{{ data: positions.map(p => Number(p.val.toFixed(2))), backgroundColor: ['#38bdf8','#22c55e','#a855f7','#f59e0b','#ec4899','#64748b'] }}]
      }},
      options: {{ plugins: {{ legend: {{ labels: {{ color: '#f8fafc' }} }} }} }}
    }});
    const histLabels = historyData.map(h => h.date);
    const histVals = historyData.map(h => h.total_val);
    const histCosts = historyData.map(h => h.total_cost ?? {data['total_cost']:.2f});
    const histChart = new Chart(document.getElementById('histChart'), {{
      type: 'line',
      data: {{
        labels: histLabels,
        datasets: [
          {{ label: 'Valeur (€)', data: histVals, borderColor: '#38bdf8', borderWidth: 3, pointRadius: 1, fill: {{ target: 1, above: 'rgba(16, 185, 129, 0.42)', below: 'rgba(239, 68, 68, 0.42)' }}, tension: 0.25 }},
          {{ label: 'Capital injecté (€)', data: histCosts, borderColor: '#e4e4e7', borderWidth: 2.5, pointRadius: 0, borderDash: [6, 4], fill: false, tension: 0.1 }}
        ]
      }},
      options: {{ plugins: {{ legend: {{ labels: {{ color: '#f8fafc' }} }} }}, scales: {{ x: {{ ticks: {{ color: '#94a3b8', maxTicksLimit: 8 }} }}, y: {{ ticks: {{ color: '#94a3b8' }} }} }} }}
    }});
    function setPeriod(p, btn) {{
      document.querySelectorAll('.btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      const n = historyData.length;
      const slice = p === '1d' ? historyData.slice(Math.max(0, n - 2)) : p === '1m' ? historyData.slice(Math.max(0, n - 30)) : historyData;
      histChart.data.labels = slice.map(h => h.date);
      histChart.data.datasets[0].data = slice.map(h => h.total_val);
      histChart.data.datasets[1].data = slice.map(h => h.total_cost ?? {data['total_cost']:.2f});
      histChart.update();
    }}
    const valueLabelsPlugin = {{
      id: 'valueLabels',
      afterDatasetsDraw(chart) {{
        const {{ ctx }} = chart;
        const meta = chart.getDatasetMeta(0);
        ctx.save();
        ctx.font = '600 11px Inter, system-ui, sans-serif';
        ctx.fillStyle = '#f4f4f5';
        ctx.textAlign = 'center';
        meta.data.forEach((pt, i) => {{
          const v = chart.data.datasets[0].data[i];
          ctx.fillText(Number(v).toFixed(0) + ' €', pt.x, pt.y - 10);
        }});
        ctx.restore();
      }}
    }};
    const projChart = new Chart(document.getElementById('projChart'), {{
      type: 'line',
      data: {{
        labels: ['Aujourd\\'hui', '+1 mois', '+1 an (prudent)', '+1 an (neutre)', '+1 an (optimiste)'],
        datasets: [
          {{
            label: 'Valeur (€)',
            data: [{data['total_val']:.2f}, {data['proj_1m_neutre']:.2f}, {data['proj_1y_prudent']:.2f}, {data['proj_1y_neutre']:.2f}, {data['proj_1y_opt']:.2f}],
            borderColor: '#38bdf8',
            borderWidth: 3,
            pointRadius: 4,
            fill: {{ target: 1, above: 'rgba(16, 185, 129, 0.42)', below: 'rgba(239, 68, 68, 0.42)' }},
            tension: 0.25
          }},
          {{
            label: 'Capital injecté (€)',
            data: [{data['total_cost']:.2f}, {data['cost_1m']:.2f}, {data['cost_1y']:.2f}, {data['cost_1y']:.2f}, {data['cost_1y']:.2f}],
            borderColor: '#e4e4e7',
            borderWidth: 2.5,
            pointRadius: 0,
            borderDash: [6, 4],
            fill: false,
            tension: 0.1
          }}
        ]
      }},
      plugins: [valueLabelsPlugin],
      options: {{
        layout: {{ padding: {{ top: 22 }} }},
        plugins: {{ legend: {{ labels: {{ color: '#f8fafc' }} }} }},
        scales: {{ x: {{ ticks: {{ color: '#94a3b8' }} }}, y: {{ ticks: {{ color: '#94a3b8' }} }} }}
      }}
    }});
    function projDca(val, annR, months, dca) {{
      const rm = annR / 12;
      for (let i = 0; i < months; i++) val = val * (1 + rm) + dca;
      return val;
    }}
    function setDca(v) {{ document.getElementById('dcaInput').value = v; updateDca(v); }}
    function updateDca(raw) {{
      const dca = Math.max(0, Number(raw) || 0);
      const val0 = {data['total_val']:.2f}, cost0 = {data['total_cost']:.2f};
      const r = {data['avg_ret']:.6f}, vol = {data['avg_vol']:.6f};
      const horizons = [
        ['1m', 1], ['1y', 12], ['2y', 24], ['5y', 60], ['10y', 120]
      ];
      horizons.forEach(([id, m]) => {{
        const p = projDca(val0, Math.max(-0.4, r - vol), m, dca);
        const n = projDca(val0, r, m, dca);
        const o = projDca(val0, r + vol, m, dca);
        const c = cost0 + m * dca;
        const g = n - c;
        document.getElementById('c' + id).textContent = c.toFixed(2) + ' €';
        document.getElementById('p' + id + '_p').textContent = p.toFixed(2) + ' €';
        document.getElementById('p' + id + '_n').textContent = n.toFixed(2) + ' €';
        document.getElementById('p' + id + '_o').textContent = o.toFixed(2) + ' €';
        const gEl = document.getElementById('g' + id);
        gEl.textContent = (g >= 0 ? '+' : '') + g.toFixed(2) + ' €';
        gEl.className = g >= 0 ? 'pos' : 'neg';
      }});
      const mN = projDca(val0, r, 1, dca), yP = projDca(val0, Math.max(-0.4, r - vol), 12, dca), yN = projDca(val0, r, 12, dca), yO = projDca(val0, r + vol, 12, dca);
      const c1m = cost0 + dca, c1y = cost0 + 12 * dca;
      projChart.data.datasets[0].data = [val0, mN, yP, yN, yO];
      projChart.data.datasets[1].data = [cost0, c1m, c1y, c1y, c1y];
      projChart.update();
    }}
  </script>
</body>
</html>
"""
    with open(out_html, "w", encoding="utf-8") as f:
        f.write(html)


def main():
    csv_files = sorted(glob.glob(os.path.join(PDF_DIR, "*.csv")))
    if not csv_files:
        print("Aucun fichier CSV trouvé dans", PDF_DIR)
        return

    cash_injected = 0.0
    referral_bonus = 0.0
    dividends = 0.0
    fees_total = 0.0
    positions = defaultdict(lambda: {"name": "", "shares": 0.0, "invested": 0.0})
    trading_txs = []
    cash_txs = []

    for path in csv_files:
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                cat, typ, acc, isin = row["category"], row["type"], row["account_type"], row["symbol"]
                amount = float(row["amount"]) if row["amount"] else 0.0
                fee = float(row["fee"]) if row["fee"] else 0.0
                shares = float(row["shares"]) if row["shares"] else 0.0
                fees_total += abs(fee)
                if cat == "CASH":
                    if typ == "CUSTOMER_INPAYMENT":
                        cash_injected += amount
                        cash_txs.append({"date": row["date"], "amount": amount})
                    elif typ == "REFERRAL":
                        referral_bonus += amount
                    elif typ == "DIVIDEND":
                        dividends += amount
                elif cat == "TRADING" and isin:
                    trading_txs.append({"date": row["date"], "type": typ, "isin": isin, "shares": shares, "amount": amount})
                    pos = positions[(acc, isin)]
                    pos["name"] = row["name"]
                    if typ == "BUY":
                        pos["shares"] += shares
                        pos["invested"] += abs(amount)
                    elif typ == "SELL":
                        pos["shares"] += shares
                        pos["invested"] -= abs(amount)

    eurusd = get_eurusd_rate()
    today = datetime.now().strftime("%Y-%m-%d")
    lines = [
        f"# Analyse Portefeuille Trade Republic — {today}",
        "",
        f"> **Source** : `{', '.join(os.path.basename(p) for p in csv_files)}`  ",
        f"> **Taux EUR/USD utilisé** : `{eurusd:.4f}`",
        "",
        "## 1. Argent injecté & Flux",
        f"- **Apports personnels (virements / Apple Pay)** : **{cash_injected:.2f} €**",
        f"- **Primes de parrainage reçues** : **{referral_bonus:.2f} €**",
        f"- **Dividendes perçus** : **{dividends:.2f} €**",
        f"- **Frais totaux prélevés** : **{fees_total:.2f} €**",
        "",
        "## 2. Positions actuelles (d'après le CSV)",
        "",
        "| Compte | Actif | ISIN | Quantité | Coût net (€) | Valeur actuelle (€) | Plus-value brute (€) |",
        "|---|---|---|---:|---:|---:|---:|",
    ]

    total_cost = total_val = cto_gain = pea_gain = weighted_ret = weighted_vol = 0.0
    pos_list = []

    for (acc, isin), pos in sorted(positions.items()):
        qty = pos["shares"]
        if qty <= 1e-6:
            continue
        cost = pos["invested"]
        total_cost += cost
        acc_label = "CTO" if acc == "DEFAULT" else acc
        mapping = ISIN_TO_TICKER.get(isin)
        stats = get_asset_stats(mapping[0], mapping[1], eurusd) if mapping else None

        if stats:
            price_eur, ann_ret, ann_vol = stats
            val = qty * price_eur
            gain = val - cost
            total_val += val
            if acc_label == "CTO":
                cto_gain += gain
            else:
                pea_gain += gain
            weighted_ret += val * ann_ret
            weighted_vol += val * ann_vol
            lines.append(f"| {acc_label} | {pos['name']} | `{isin}` | {qty:.6f} | {cost:.2f} € | {val:.2f} € | {gain:+.2f} € |")
            pct = (gain / cost * 100.0) if cost > 0 else 0.0
            pos_list.append({"account": acc_label, "name": pos["name"], "isin": isin, "qty": qty, "cost": cost, "val": val, "gain": gain, "pct": pct, "ccy": mapping[1]})
        else:
            val = MANUAL_VALUES.get(isin, cost)
            gain = val - cost
            total_val += val
            if acc_label == "CTO":
                cto_gain += gain
            else:
                pea_gain += gain
            val_label = f"{val:.2f} € (manuel)" if isin in MANUAL_VALUES else "N/D (non coté / privé)"
            gain_label = f"{gain:+.2f} €" if isin in MANUAL_VALUES else "N/D"
            lines.append(f"| {acc_label} | {pos['name']} | `{isin}` | {qty:.6f} | {cost:.2f} € | {val_label} | {gain_label} |")
            pct = (gain / cost * 100.0) if cost > 0 else 0.0
            pos_list.append({"account": acc_label, "name": pos["name"], "isin": isin, "qty": qty, "cost": cost, "val": val, "gain": gain, "pct": pct, "ccy": "USD" if isin.startswith("US") else "EUR"})

    gross_gain = total_val - total_cost
    cto_tax = max(0.0, cto_gain) * 0.30
    pea_tax_if_withdraw = max(0.0, pea_gain) * 0.30
    net_gain_keep_pea = gross_gain - cto_tax
    net_gain_withdraw_all = gross_gain - cto_tax - pea_tax_if_withdraw

    monthly_dca = 55.0  # 15€ MSCI World Swap + 15€ NVIDIA + 25€ Stoxx Europe
    avg_ret = (weighted_ret / total_val) if total_val > 0 else 0.05
    avg_vol = (weighted_vol / total_val) if total_val > 0 else 0.15

    def project_with_dca(val: float, ann_r: float, months: int, dca: float) -> float:
        rm = ann_r / 12.0
        for _ in range(months):
            val = val * (1.0 + rm) + dca
        return val

    m_neutre = project_with_dca(total_val, avg_ret, 1, monthly_dca)
    m_prudent = project_with_dca(total_val, avg_ret - avg_vol, 1, monthly_dca)
    m_opt = project_with_dca(total_val, avg_ret + avg_vol, 1, monthly_dca)
    y_neutre = project_with_dca(total_val, avg_ret, 12, monthly_dca)
    y_prudent = project_with_dca(total_val, max(-0.4, avg_ret - avg_vol), 12, monthly_dca)
    y_opt = project_with_dca(total_val, avg_ret + avg_vol, 12, monthly_dca)

    lines.extend([
        "",
        f"**Total coût net** : **{total_cost:.2f} €** | **Valeur actuelle estimée** : **{total_val:.2f} €** | **Plus-value brute** : **{gross_gain:+.2f} €**",
        "",
        "## 3. Fiscalité & Gain net après imposition",
        f"- **CTO (PFU 30 %)** : plus-value `{cto_gain:+.2f} €` → impôt estimé `{cto_tax:.2f} €`",
        f"- **PEA (< 5 ans)** : plus-value `{pea_gain:+.2f} €` → **0 €** tant que tu ne retires pas (`{pea_tax_if_withdraw:.2f} €` si retrait avant 5 ans)",
        f"- **Gain net après impôt (en gardant le PEA investi)** : **{net_gain_keep_pea:+.2f} €**",
        f"- **Gain net après impôt (si retrait total aujourd'hui)** : **{net_gain_withdraw_all:+.2f} €**",
        "",
        "## 4. Estimations futures (avec plan DCA 55 €/mois)",
        f"> Rendement annuel moyen pondéré : `{avg_ret*100:.1f} %` | Volatilité annuelle : `{avg_vol*100:.1f} %` | DCA : `55 €/mois` (15 € MSCI World + 15 € NVIDIA + 25 € Stoxx Europe)",
        "",
        "| Horizon | Scénario Prudent | Scénario Neutre | Scénario Optimiste |",
        "|---|---:|---:|---:|",
        f"| **Dans 1 mois** | {m_prudent:.2f} € | {m_neutre:.2f} € | {m_opt:.2f} € |",
        f"| **Dans 1 an** | {y_prudent:.2f} € | {y_neutre:.2f} € | {y_opt:.2f} € |",
    ])

    os.makedirs(ANALYSES_DIR, exist_ok=True)
    out_md = os.path.join(ANALYSES_DIR, f"analyse_{today}.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    hist_path = os.path.join(ANALYSES_DIR, "history.json")
    history = []
    if os.path.exists(hist_path):
        with open(hist_path, "r", encoding="utf-8") as f:
            history = json.load(f)
    history = [h for h in history if h.get("date") != today]
    history.append({"date": today, "total_val": round(total_val, 2), "total_cost": round(total_cost, 2)})
    with open(hist_path, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2)

    past_evolution = compute_past_evolution(trading_txs, cash_txs, eurusd)
    if past_evolution:
        past_evolution[-1]["total_val"] = round(total_val, 2)

    y2_n = project_with_dca(total_val, avg_ret, 24, monthly_dca)
    y2_p = project_with_dca(total_val, max(-0.4, avg_ret - avg_vol), 24, monthly_dca)
    y2_o = project_with_dca(total_val, avg_ret + avg_vol, 24, monthly_dca)
    y5_n = project_with_dca(total_val, avg_ret, 60, monthly_dca)
    y5_p = project_with_dca(total_val, max(-0.4, avg_ret - avg_vol), 60, monthly_dca)
    y5_o = project_with_dca(total_val, avg_ret + avg_vol, 60, monthly_dca)
    y10_n = project_with_dca(total_val, avg_ret, 120, monthly_dca)
    y10_p = project_with_dca(total_val, max(-0.4, avg_ret - avg_vol), 120, monthly_dca)
    y10_o = project_with_dca(total_val, avg_ret + avg_vol, 120, monthly_dca)

    cto_val = sum(p["val"] for p in pos_list if p["account"] == "CTO")
    pea_val = sum(p["val"] for p in pos_list if p["account"] == "PEA")
    usd_val = sum(p["val"] for p in pos_list if p["ccy"] == "USD")
    eur_val = sum(p["val"] for p in pos_list if p["ccy"] == "EUR")
    top_pos = max(pos_list, key=lambda p: p["val"], default={"name": "-", "val": 0.0})

    out_html = os.path.join(ANALYSES_DIR, "dashboard.html")
    generate_dashboard(
        {
            "date": today,
            "eurusd": eurusd,
            "cash_injected": cash_injected,
            "referral_bonus": referral_bonus,
            "total_injected": cash_injected + referral_bonus,
            "total_val": total_val,
            "total_cost": total_cost,
            "avg_ret": avg_ret,
            "avg_vol": avg_vol,
            "gross_gain": gross_gain,
            "gain_vs_perso": total_val - cash_injected,
            "net_gain_keep_pea": net_gain_keep_pea,
            "proj_1m_prudent": m_prudent,
            "proj_1m_neutre": m_neutre,
            "proj_1m_opt": m_opt,
            "cost_1m": total_cost + monthly_dca,
            "gain_1m_neutre": m_neutre - (total_cost + monthly_dca),
            "proj_1y_prudent": y_prudent,
            "proj_1y_neutre": y_neutre,
            "proj_1y_opt": y_opt,
            "cost_1y": total_cost + 12 * monthly_dca,
            "gain_1y_neutre": y_neutre - (total_cost + 12 * monthly_dca),
            "proj_2y_prudent": y2_p, "proj_2y_neutre": y2_n, "proj_2y_opt": y2_o,
            "cost_2y": total_cost + 24 * monthly_dca, "gain_2y_neutre": y2_n - (total_cost + 24 * monthly_dca),
            "proj_5y_prudent": y5_p, "proj_5y_neutre": y5_n, "proj_5y_opt": y5_o,
            "cost_5y": total_cost + 60 * monthly_dca, "gain_5y_neutre": y5_n - (total_cost + 60 * monthly_dca),
            "proj_10y_prudent": y10_p, "proj_10y_neutre": y10_n, "proj_10y_opt": y10_o,
            "cost_10y": total_cost + 120 * monthly_dca, "gain_10y_neutre": y10_n - (total_cost + 120 * monthly_dca),
            "cto_pct": (cto_val / total_val * 100.0) if total_val > 0 else 0.0,
            "pea_pct": (pea_val / total_val * 100.0) if total_val > 0 else 0.0,
            "eur_pct": (eur_val / total_val * 100.0) if total_val > 0 else 0.0,
            "usd_pct": (usd_val / total_val * 100.0) if total_val > 0 else 0.0,
            "top_name": top_pos["name"],
            "top_pct": (top_pos["val"] / total_val * 100.0) if total_val > 0 else 0.0,
            "positions": pos_list,
        },
        past_evolution if past_evolution else history,
        out_html,
    )
    print(f"Analyse & Dashboard générés : {out_html}")


if __name__ == "__main__":
    main()
