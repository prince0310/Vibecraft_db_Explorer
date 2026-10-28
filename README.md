# Vibecraft DB Explorer

A small **read-only** web app to browse the Vibecraft Postgres databases from your own computer: log in, pick a database, click tables, run SQL, export CSV and draw charts.

It runs only on your machine (`127.0.0.1`). Your password stays in memory and is never saved. Every query runs read-only, so nothing in the database can be changed by mistake.

## Start

You need Python 3 and the **company VPN** switched on.

```bash
git clone https://github.com/prince0310/Vibecraft_db_Explorer.git
cd Vibecraft_db_Explorer
./run.sh
```

Then open **http://127.0.0.1:8765** in your browser. The first run sets up everything it needs automatically. Press `Ctrl+C` in the terminal to stop it.

## 1. Log in

Choose one of the two tabs.

**Connection URL**: paste the full URL and click **Connect**.

```
postgresql://USER:PASSWORD@HOST:5432/DATABASE
```

![Login with a connection URL](docs/login-url.png)

**Fill manually**: enter host, user and password. The **Database** dropdown then loads every database on the server, so you pick one and click **Connect**.

![Login by filling the fields](docs/login-manual.png)

## 2. Explore

![Explorer: tables on the left, SQL and results on the right](docs/explorer.png)

- **Left:** the tables in the current database. Click one to see its columns and first rows. A 🔒 means your login can't read that table.
- **Top:** switch to another database on the same server from the dropdown. **Disconnect** takes you back to the login screen.
- **Middle:** write SQL and press **Run** (or `Ctrl+Enter`). **Recent queries** keeps your history.
- **Results:** sort by clicking a column, or download with **CSV**.

## 3. Chart

Switch to the **Chart** tab to plot any result. Pick the chart type and the label and value columns.

![Chart of a query result](docs/chart.png)

## Notes

- **"permission denied for table …"** means your user can't read that database's data. Ask the Vibecraft admin for read access, or log in with that app's own user.
- Queries stop after 30 seconds and return at most 5,000 rows.
