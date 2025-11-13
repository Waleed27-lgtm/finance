import os

from cs50 import SQL
from flask import Flask, flash, redirect, render_template, request, session
from flask_session import Session
from werkzeug.security import check_password_hash, generate_password_hash

from helpers import apology, login_required, lookup, usd

# ----------------------------------------------------------------------
# Configure application
app = Flask(__name__)

# Custom filter for USD formatting
app.jinja_env.filters["usd"] = usd

# Configure session to use filesystem
app.config["SESSION_PERMANENT"] = False
app.config["SESSION_TYPE"] = "filesystem"
Session(app)

# Configure CS50 Library to use SQLite database
db = SQL("sqlite:///finance.db")


@app.after_request
def after_request(response):
    """Ensure responses aren't cached."""
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Expires"] = 0
    response.headers["Pragma"] = "no-cache"
    return response


# ----------------------------------------------------------------------
@app.route("/")
@login_required
def index():
    """Show portfolio of stocks"""
    stocks = db.execute(
        """SELECT symbol, SUM(shares) AS total_shares
           FROM transactions
           WHERE user_id = :user_id
           GROUP BY symbol
           HAVING total_shares > 0""",
        user_id=session["user_id"]
    )

    # Get user's current cash balance
    cash = db.execute(
        "SELECT cash FROM users WHERE id = :user_id",
        user_id=session["user_id"]
    )[0]["cash"]

    total_value = 0
    for stock in stocks:
        quote = lookup(stock["symbol"])
        if not quote:
            continue
        stock["name"] = quote["name"]
        stock["price"] = quote["price"]
        stock["value"] = quote["price"] * stock["total_shares"]
        total_value += stock["value"]

    grand_total = total_value + cash

    return render_template(
        "index.html",
        stocks=stocks,
        cash=usd(cash),
        total_value=usd(total_value),
        grand_total=usd(grand_total)
    )


# ----------------------------------------------------------------------
@app.route("/buy", methods=["GET", "POST"])
@login_required
def buy():
    """Buy shares of stock"""
    if request.method == "POST":
        symbol = request.form.get("symbol")
        shares_str = request.form.get("shares")

        if not symbol:
            return apology("must provide stock symbol", 400)
        if not shares_str or not shares_str.isdigit() or int(shares_str) <= 0:
            return apology("must provide positive integer shares", 400)

        symbol = symbol.upper()
        shares = int(shares_str)

        quote = lookup(symbol)
        if not quote:
            return apology("invalid stock symbol", 400)

        total_cost = shares * quote["price"]

        # Check user's cash
        cash = db.execute(
            "SELECT cash FROM users WHERE id = :user_id",
            user_id=session["user_id"]
        )[0]["cash"]

        if cash < total_cost:
            return apology("not enough cash", 400)

        # Deduct cash
        db.execute(
            "UPDATE users SET cash = cash - :cost WHERE id = :user_id",
            cost=total_cost,
            user_id=session["user_id"]
        )

        # Add transaction
        db.execute(
            """INSERT INTO transactions (user_id, symbol, shares, price)
               VALUES (:user_id, :symbol, :shares, :price)""",
            user_id=session["user_id"],
            symbol=symbol,
            shares=shares,
            price=quote["price"]
        )

        flash(f"Bought {shares} share(s) of {symbol} for {usd(total_cost)}!")
        return redirect("/")

    return render_template("buy.html")


# ----------------------------------------------------------------------
@app.route("/history")
@login_required
def history():
    """Show history of transactions"""
    transactions = db.execute(
        """SELECT * FROM transactions
           WHERE user_id = :user_id
           ORDER BY timestamp DESC""",
        user_id=session["user_id"]
    )
    return render_template("history.html", transactions=transactions)


# ----------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    """Log user in"""
    session.clear()

    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")

        if not username:
            return apology("must provide username", 403)
        if not password:
            return apology("must provide password", 403)

        rows = db.execute("SELECT * FROM users WHERE username = ?", username)

        if len(rows) != 1 or not check_password_hash(rows[0]["hash"], password):
            return apology("invalid username and/or password", 403)

        session["user_id"] = rows[0]["id"]
        return redirect("/")

    return render_template("login.html")


# ----------------------------------------------------------------------
@app.route("/logout")
def logout():
    """Log user out"""
    session.clear()
    return redirect("/login")


# ----------------------------------------------------------------------
@app.route("/quote", methods=["GET", "POST"])
@login_required
def quote():
    """Get stock quote"""
    if request.method == "POST":
        symbol = request.form.get("symbol")
        if not symbol:
            return apology("must provide symbol", 400)

        quote = lookup(symbol.upper())
        if not quote:
            return apology("invalid symbol", 400)

        return render_template("quote.html", quote=quote)

    return render_template("quote.html")


# ----------------------------------------------------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    """Register user"""
    session.clear()

    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        confirmation = request.form.get("confirmation")

        if not username:
            return apology("must provide username", 400)
        if not password:
            return apology("must provide password", 400)
        if password != confirmation:
            return apology("passwords do not match", 400)

        # Check username availability
        if db.execute("SELECT 1 FROM users WHERE username = ?", username):
            return apology("username already taken", 400)

        hash_pw = generate_password_hash(password)
        db.execute("INSERT INTO users (username, hash) VALUES (?, ?)", username, hash_pw)

        # Log user in automatically
        user_id = db.execute("SELECT id FROM users WHERE username = ?", username)[0]["id"]
        session["user_id"] = user_id

        flash("Registered successfully!")
        return redirect("/")

    return render_template("register.html")


# ----------------------------------------------------------------------
@app.route("/sell", methods=["GET", "POST"])
@login_required
def sell():
    """Sell shares of stock"""
    # Fetch user's owned stocks
    owned = db.execute(
        """SELECT symbol, SUM(shares) AS total
           FROM transactions
           WHERE user_id = :user_id
           GROUP BY symbol
           HAVING total > 0""",
        user_id=session["user_id"]
    )

    if request.method == "POST":
        symbol = request.form.get("symbol")
        shares_str = request.form.get("shares")

        if not symbol:
            return apology("must select a stock", 400)
        if not shares_str or not shares_str.isdigit() or int(shares_str) <= 0:
            return apology("invalid share count", 400)

        shares = int(shares_str)
        symbol = symbol.upper()

        # Check ownership
        total_owned = next((s["total"] for s in owned if s["symbol"] == symbol), 0)
        if total_owned < shares:
            return apology("not enough shares", 400)

        quote = lookup(symbol)
        if not quote:
            return apology("invalid symbol", 400)

        proceeds = shares * quote["price"]

        # Update cash
        db.execute(
            "UPDATE users SET cash = cash + :amount WHERE id = :user_id",
            amount=proceeds,
            user_id=session["user_id"]
        )

        # Record sale (negative shares)
        db.execute(
            """INSERT INTO transactions (user_id, symbol, shares, price)
               VALUES (:user_id, :symbol, :shares, :price)""",
            user_id=session["user_id"],
            symbol=symbol,
            shares=-shares,
            price=quote["price"]
        )

        flash(f"Sold {shares} share(s) of {symbol} for {usd(proceeds)}!")
        return redirect("/")

    return render_template("sell.html", stocks=owned)


