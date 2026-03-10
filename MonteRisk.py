import streamlit as st
import numpy as np
import pandas as pd
import yfinance as yf
import matplotlib.pyplot as plt
import requests
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
import io
import datetime
import tempfile

st.title("Portfolio Risk Simulation Dashboard")

# -------------------------------------------------
# Fetch Nifty 50 Constituents from NSE
# -------------------------------------------------

@st.cache_data(ttl=86400)
def fetch_nifty50():

    url = "https://www.nseindia.com/api/equity-stockIndices?index=NIFTY%2050"

    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept-Language": "en-US,en;q=0.9"
    }

    session = requests.Session()
    session.get("https://www.nseindia.com", headers=headers)

    response = session.get(url, headers=headers)
    data = response.json()["data"]

    symbols = []

    for item in data:

        symbol = item["symbol"]

        # Remove index rows like "NIFTY 50"
        if " " not in symbol:

            symbols.append(symbol + ".NS")

    return symbols


# fallback list if NSE unavailable
fallback_nifty50 = [
"RELIANCE.NS","INFY.NS","ICICIBANK.NS","HDFCBANK.NS","SBIN.NS","TCS.NS",
"AXISBANK.NS","ITC.NS","LT.NS","KOTAKBANK.NS","HINDUNILVR.NS","ASIANPAINT.NS",
"BAJFINANCE.NS","BAJAJFINSV.NS","BHARTIARTL.NS","TITAN.NS","ULTRACEMCO.NS",
"MARUTI.NS","SUNPHARMA.NS","WIPRO.NS"
]

try:
    nifty50 = fetch_nifty50()
except:
    nifty50 = fallback_nifty50

market = ["^NSEI"]

MIBOR = 0.066
div_yield = 0.0015

# -------------------------------------------------
# Portfolio Input Method
# -------------------------------------------------

st.header("Portfolio Setup")

method = st.radio(
"Select Portfolio Input Method",
["Upload Excel", "Manual Portfolio"]
)

portfolio_df = None

# -------------------------------------------------
# Upload Excel Portfolio
# -------------------------------------------------

if method == "Upload Excel":

    file = st.file_uploader("Upload Portfolio Excel", type=["xlsx"])

    if file:

        portfolio_df = pd.read_excel(file, header=1)

        portfolio_df.columns = portfolio_df.columns.str.strip()

        stock_col = None
        qty_col = None

        for col in portfolio_df.columns:

            if col.lower() in ["stock","ticker","symbol"]:
                stock_col = col

            if col.lower() in ["quantity","qty","shares"]:
                qty_col = col

        if stock_col is None or qty_col is None:

            st.error("Excel must contain Stock/Ticker and Quantity columns")
            st.stop()

        stocks = portfolio_df[stock_col].astype(str).tolist()
        quantities = portfolio_df[qty_col].values

        # convert to NSE tickers
        stocks = [s if ".NS" in s else s + ".NS" for s in stocks]

        portfolio_df = pd.DataFrame({
            "Stock": stocks,
            "Quantity": quantities
        })

        st.subheader("Uploaded Portfolio")
        st.dataframe(portfolio_df)

# -------------------------------------------------
# Manual Portfolio Builder
# -------------------------------------------------

if method == "Manual Portfolio":

    st.subheader("Select Stocks From Nifty 50")

    selected_stocks = []
    quantities = []

    cols = st.columns(3)

    for i, stock in enumerate(nifty50):

        column = cols[i % 3]

        with column:

            label = stock.replace(".NS","")

            row = st.columns([3,1])

            with row[0]:
                checked = st.checkbox(label, key=stock)

            with row[1]:

                if checked:

                    qty = st.number_input(
                        "",
                        min_value=1,
                        value=1,
                        key=f"qty_{stock}"
                    )

                    selected_stocks.append(stock)
                    quantities.append(qty)

    if len(selected_stocks) > 0:

        portfolio_df = pd.DataFrame({
            "Stock": selected_stocks,
            "Quantity": quantities
        })

        st.subheader("Your Portfolio")
        st.dataframe(portfolio_df)

# -------------------------------------------------
# Simulation Parameters
# -------------------------------------------------

st.header("Simulation Settings")

days_to_expiry = st.number_input("Days to Expiry", min_value=1, value=30)

iteration = int(
st.number_input(
"Number of Simulations",
min_value=1000,
max_value=50000,
value=10000
)
)

# -------------------------------------------------
# Run Monte Carlo Simulation
# -------------------------------------------------

if st.button("Run Simulation") and portfolio_df is not None:

    stocks = portfolio_df["Stock"].tolist()
    quantities = portfolio_df["Quantity"].values

    tickers = stocks + market

    st.write("Downloading market data...")

    data = yf.download(tickers, period="1y")["Close"]

    # separate stocks and index
    stock_data = data.drop(columns="^NSEI", errors="ignore")

    stock_data = stock_data.dropna(axis=1)

    market_data = data["^NSEI"]

    data = pd.concat([stock_data, market_data], axis=1)

    stocks = list(stock_data.columns)
    tickers = stocks + ["^NSEI"]

    log_returns = np.log(data / data.shift(1)).dropna()

    mean_return = log_returns.mean()
    cov_matrix = log_returns.cov()

    simulated_returns = np.random.multivariate_normal(
        mean_return,
        cov_matrix,
        iteration
    )

    simulated_returns_table = pd.DataFrame(
        simulated_returns,
        columns=tickers
    )

    current_prices = yf.download(
        tickers,
        period="1d"
    )["Close"].iloc[-1]

    simulated_returns_table = (simulated_returns_table + 1) * current_prices.values

    simulated_returns_table["Simulated Portfolio Total"] = np.dot(
        simulated_returns_table[stocks],
        quantities[:len(stocks)]
    )

    current_portfolio_value = np.dot(
        current_prices[stocks],
        quantities[:len(stocks)]
    )

    spot_value = current_prices.get("^NSEI")

    simulated_returns_table["Simulated_Future"] = simulated_returns_table["^NSEI"] * np.exp(
        (MIBOR - div_yield) * (days_to_expiry / 365)
    )

    simulated_returns_table["Future_Losses"] = spot_value - simulated_returns_table["Simulated_Future"]

    simulated_returns_table["Losses"] = current_portfolio_value - simulated_returns_table["Simulated Portfolio Total"]

    # Risk Metrics

    Var99 = np.percentile(simulated_returns_table["Losses"], 1)

    ES99 = np.mean(
        simulated_returns_table[
            simulated_returns_table["Losses"] < Var99
        ]["Losses"]
    )

    hedging = simulated_returns_table["Losses"] - simulated_returns_table["Future_Losses"]

    VarH = np.percentile(hedging,1)

    ESH = np.mean(hedging[hedging < VarH])

    st.header("Risk Metrics")

    st.write("Portfolio VaR (99%) :", round(Var99,2))
    st.write("Portfolio Expected Shortfall :", round(ES99,2))
    st.write("Hedged VaR :", round(VarH,2))
    st.write("Hedged Expected Shortfall :", round(ESH,2))

    # Loss Distribution Chart

    fig, ax = plt.subplots()

    ax.hist(simulated_returns_table["Losses"], bins=50)

    ax.set_title("Loss Distribution")
    ax.set_xlabel("Loss")
    ax.set_ylabel("Frequency")

    st.pyplot(fig)

    st.session_state["results"] = simulated_returns_table
    st.session_state["chart"] = fig
    st.session_state["Var"] = Var99
    st.session_state["ES"] = ES99
    st.session_state["VarH"] = VarH
    st.session_state["ESH"] = ESH
    st.session_state["portfolio"] = portfolio_df
    st.session_state["portfolio_value"] = current_portfolio_value

# -------------------------------------------------
# Generate PDF Report
# -------------------------------------------------

if st.button("Generate Professional Report") and "results" in st.session_state:

    styles = getSampleStyleSheet()

    portfolio = st.session_state["portfolio"]
    portfolio_value = st.session_state["portfolio_value"]
    Var99 = st.session_state["Var"]
    ES99 = st.session_state["ES"]
    VarH = st.session_state["VarH"]
    ESH = st.session_state["ESH"]
    fig = st.session_state["chart"]

    img_buf = io.BytesIO()
    fig.savefig(img_buf, format="png")
    img_buf.seek(0)

    with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as tmp:

        tmp.write(img_buf.getvalue())
        chart_path = tmp.name

    pdf_buffer = io.BytesIO()

    doc = SimpleDocTemplate(pdf_buffer, pagesize=A4)

    elements = []

    elements.append(Paragraph("Portfolio Risk Simulation Report", styles["Title"]))
    elements.append(Spacer(1,20))

    date = datetime.datetime.now().strftime("%Y-%m-%d")

    elements.append(Paragraph(f"Generated on: {date}", styles["Normal"]))
    elements.append(Spacer(1,20))

    elements.append(Paragraph("Portfolio Holdings", styles["Heading2"]))

    table_data = [portfolio.columns.tolist()] + portfolio.values.tolist()

    table = Table(table_data)

    table.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),colors.grey),
        ("TEXTCOLOR",(0,0),(-1,0),colors.whitesmoke),
        ("GRID",(0,0),(-1,-1),1,colors.black)
    ]))

    elements.append(table)

    elements.append(Spacer(1,20))

    elements.append(Paragraph(f"Current Portfolio Value: {round(portfolio_value,2)}", styles["Normal"]))

    elements.append(Spacer(1,20))

    elements.append(Paragraph("Risk Metrics", styles["Heading2"]))

    risk_data = [
        ["Metric","Value"],
        ["VaR (99%)", round(Var99,2)],
        ["Expected Shortfall", round(ES99,2)],
        ["Hedged VaR", round(VarH,2)],
        ["Hedged Expected Shortfall", round(ESH,2)]
    ]

    risk_table = Table(risk_data)

    risk_table.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),colors.grey),
        ("GRID",(0,0),(-1,-1),1,colors.black)
    ]))

    elements.append(risk_table)

    elements.append(Spacer(1,30))

    elements.append(Paragraph("Loss Distribution", styles["Heading2"]))
    elements.append(Image(chart_path, width=450, height=300))

    interpretation = f"""
    The portfolio has a 99% Value at Risk of {round(Var99,2)}.
    There is a 1% probability the loss could exceed this level.
    Hedging reduces the risk exposure to {round(VarH,2)}.
    """

    elements.append(Spacer(1,20))
    elements.append(Paragraph("Risk Interpretation", styles["Heading2"]))
    elements.append(Paragraph(interpretation, styles["Normal"]))

    doc.build(elements)

    pdf_buffer.seek(0)

    st.download_button(
        label="Download PDF Report",
        data=pdf_buffer,
        file_name="Portfolio_Risk_Report.pdf",
        mime="application/pdf"
    )

    st.success("Professional Report Generated")