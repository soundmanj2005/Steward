# Steward by FlexTek

A self-hosted personal finance app in the spirit of Mint. It links your bank accounts through
Plaid, categorizes spending automatically, and covers budgets, bills, goals, investments, debt
payoff, a side-business P&L with mileage and estimated taxes, a document vault, statement import
and an optional AI assistant.

https://github.com/user-attachments/assets/c060b103-e4d5-424a-aa62-b367019407e9

**Steward is source-available for personal, noncommercial use** under the
[PolyForm Noncommercial License 1.0.0](LICENSE). Tracking your own business's income and
expenses in it is fine. What's not allowed is making money from Steward itself: selling it,
offering it as a hosted or paid service, or building it into a product you sell. No commercial
licenses are offered at this time.

**Steward is free and always will be.** If it saves you time or money, you can
[support Steward on Ko-fi](https://ko-fi.com/soundmanj2005). Donations are optional and don't unlock anything.

**Steward is self-hosted only.** There is no hosted service and no account to sign up for. You run
it on your own computer or home server, with your own Plaid keys, and your data stays there.
Nothing is sent anywhere except to Plaid when it pulls your transactions (and, only if you turn on
Ask Steward, the figures a question needs to Anthropic's API). The database is a single SQLite file
in `data/`, and the bank tokens inside it are encrypted.

> **Use at your own risk.** Steward is provided as is, with no warranty. It is not financial,
> investment, tax or legal advice, and its figures can be wrong. The authors are not liable for
> any loss of money or data. See [Disclaimer](#disclaimer) and [DISCLAIMER.md](DISCLAIMER.md).
> It has not had a professional security audit; read [SECURITY.md](SECURITY.md) before you
> expose it beyond your own machine.

<p align="center"><img src="docs/screenshots/dashboard.png" width="860" alt="Steward's Dashboard with net worth, assets, liabilities and debt, cash, investments, upcoming bills, the financial health score and net worth milestones"></p>

## Contents

- [What Steward does](#what-steward-does)
- [Setup](#setup): [Windows installer](#windows-installer-easiest-on-windows), [your own computer](#option-1-your-own-computer-windows-macos-linux), [Docker](#option-2-docker-on-a-home-server-or-nas), [Unraid](#option-3-unraid), [after it's running](#after-its-running), [troubleshooting](#if-something-goes-wrong)
- [How to use Steward](#how-to-use-steward): [your first hour](#your-first-hour), [your money routine](#your-money-routine)
- [Getting a license key](#getting-a-license-key)
- [Feature guide](#linking-real-banks): every tab and setting in detail
- [How it works](#how-it-works), [your data](#your-data), [disclaimer](#disclaimer), [license](#license), [support Steward](#support-steward)

## What Steward does

Steward pulls every account you have into one place (checking, savings, credit cards, loans,
401(k)s, brokerages, your house and car) and keeps it current with a sync once a day. Every
transaction is categorized for you, so the charts, budgets, bills and reports fill themselves in.
You fix a category once, tell Steward to make it a rule, and it stays fixed.

Each tab along the top covers one job. Every tab except Dashboard, Transactions and Accounts can be
turned off under **Settings > Features** if you don't need it.

| Tab | What you use it for |
|---|---|
| **Dashboard** | Net worth, assets, debts and this month's savings at a glance. Net worth over time, income vs spending vs savings, spending by category, where your money sits, a 0 to 100 financial health score and net worth milestones. |
| **Budgets** | **Monthly** limits per category, tracked live from your transactions. **Sinking funds** for known costs (car insurance, tires, Christmas, a trip), with spending periods and gift lists. **Goals** like an emergency fund, with how much to save each month. |
| **Bills** | Every bill with its due date, amount, autopay and a link to where you pay it. Bills mark themselves paid when the payment shows up. **Subscriptions** finds recurring charges and flags price increases. |
| **Debt** | **Payoff**: every card and loan with its rate, payment, payoff date and interest, plus avalanche vs snowball plans. **Credit**: your credit scores over time and new accounts or inquiries. |
| **Plan** | A 30 to 90 day **cash flow forecast** that warns you before a low day, and the **Go independent** planner: what a side business must earn to replace your job and benefits, and how long your cash would last. |
| **Business** | Off until you turn it on. Tag transactions to a side business for its own profit and loss by Schedule C line, quarterly estimated taxes, a year-end package for your accountant, and a mileage and per diem log. |
| **Investments** | Holdings, gains vs what you paid, value over time, and your mix by type and account. |
| **Reports** | **Statements**: a monthly income statement and balance sheet, and month-end close. **Trends**: everything that repeats and how spending moves. **People my age**: how you compare with Federal Reserve survey numbers. |
| **Documents** | A vault for W-2s, 1099s, policies, contracts and IDs with reminders before something expires, plus W-2 import. |
| **Transactions** | Search, filter, recategorize, split, tag, add notes, attach receipts and export to CSV. |
| **Accounts** | Link banks through Plaid, import OFX, QFX, CSV or PDF statements, add your house, car and other assets, reconcile against statements, and load demo data. |
| **Ask** | Optional. Ask questions about your money in plain English, answered by Claude. Appears once you add your own Anthropic API key. |

The profile button at the top left opens **Profile**, **Settings** (feature switches, rules,
categories, alerts, people and sign-in, backups, license) and **Sign out**. The bell next to
**Sync now** shows alerts.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/budgets.png" alt="Budgets tab: monthly budget per category with spent and left"><br><sub><b>Budgets</b>: each bar fills from your real spending; the thin line marks how far through the month you are.</sub></td>
<td width="50%"><img src="docs/screenshots/bills.png" alt="Bills tab: upcoming bills with due dates, pay links and paid status"><br><sub><b>Bills</b>: what's due, what's overdue, and a Pay button that opens the biller's site.</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/debt.png" alt="Debt tab: total owed over time and each debt's rate and payoff date"><br><sub><b>Debt</b>: what you owe over time, each debt's rate and when it's paid off.</sub></td>
<td><img src="docs/screenshots/plan.png" alt="Plan tab: the go independent planner with revenue needed and runway"><br><sub><b>Plan</b>: what your business must earn to replace your salary, and your runway.</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/business.png" alt="Business tab: profit and loss chart and expenses by Schedule C line"><br><sub><b>Business</b>: profit and loss with expenses grouped by Schedule C line.</sub></td>
<td><img src="docs/screenshots/investments.png" alt="Investments tab: invested total, gains and value over time"><br><sub><b>Investments</b>: value over time and what you own, by type.</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/reports.png" alt="Reports tab: monthly income statement"><br><sub><b>Reports</b>: a monthly income statement compared with last month and your average.</sub></td>
<td><img src="docs/screenshots/transactions.png" alt="Transactions tab: receipts waiting for a match and the transaction list"><br><sub><b>Transactions</b>: receipts waiting to be matched and every transaction, searchable.</sub></td>
</tr>
</table>

All screenshots use the built-in demo data, not anyone's real accounts.

## Setup

Pick the way you want to run Steward. You can start on your own computer and move to a server
later; your data folder moves with you (see [Moving to another machine](#moving-to-another-machine)).

| Where | Best for | Reachable from |
|---|---|---|
| [Windows installer](#windows-installer-easiest-on-windows) | A Windows PC, with no Python or Docker to set up | That PC, or your home network if you tick the box |
| [Your own computer](#option-1-your-own-computer-windows-macos-linux) (Windows, macOS, Linux) | Trying it out, or one person on one computer | That computer only |
| [Docker](#option-2-docker-on-a-home-server-or-nas) | A home server or NAS that's always on | Your home network |
| [Unraid](#option-3-unraid) | Unraid servers, installed from the Apps tab | Your home network |

### Before you start

- **Nothing is required to try it.** Demo data shows every chart without a bank account or keys.
- **A password of 12+ characters** if you run it in Docker or on Unraid. The container won't
  start without one.
- **Plaid keys** (free) when you're ready to link real banks. Paste them under **Settings > Bank connections**,
  or set them in Docker, Unraid or `.env`. See [Linking real banks](#linking-real-banks).
  Without them you can still import OFX, QFX, CSV or PDF statements.
- **Optional:** a free RentCast key for home values, SMTP details for email alerts and the monthly
  digest, an Anthropic API key for **Ask**, and a backup passphrase. All are listed in
  [`.env.example`](.env.example) and described in [Settings you can put in .env](#settings-you-can-put-in-env).

### Option 1: your own computer (Windows, macOS, Linux)

Run this way, Steward listens on `127.0.0.1` only, so nothing else on your network can reach it,
and no password is needed.

#### Windows installer (easiest on Windows)

1. Download **`Steward-Setup-<version>.exe`** from the [latest release](https://github.com/soundmanj2005/steward/releases/latest).
2. Run it. The installer isn't code-signed yet, so Windows may say it "protected your PC": press
   **More info**, then **Run anyway**.
3. Choose your options. Tick **Let my phone and other devices on my home network use Steward**
   only if you want the [phone app](mobile/) or other computers to reach it; you'll then set a
   password of 12+ characters.
4. When it finishes, Steward opens in your browser at http://127.0.0.1:8090. Later, use the
   **Steward** shortcut in the Start menu.

Steward runs as a Windows service, so it starts with the computer and keeps running (and syncing
at 6 AM) without anyone signed in. It brings its own copy of Python; you don't install anything else.

- **Your data** (database, encryption key, backups) is in `C:\ProgramData\Steward\data`. Only
  administrators can open that folder. Back it up like any other folder, or turn on encrypted
  nightly backups.
- **Plaid keys** can be pasted in the app under **Settings > Bank connections**. Other
  **settings** go in `C:\ProgramData\Steward\steward.env` (same names as
  [`.env.example`](.env.example)). Open Notepad with **Run as administrator** to edit it, then restart
  the **Steward** service (Start menu > Services, or `net stop Steward` and `net start Steward`).
- **Updating**: run the newer installer over the old one. Your data and settings stay.
- **Network access**: the installer opens port 8090 in the Windows firewall for *Private* networks
  only. If your phone can't connect, check that Windows calls your home Wi-Fi a private network
  (Settings > Network & internet > your network > Private). To change the password or turn
  network access off, run the installer again.
- **Uninstalling** (Settings > Apps) removes the program, the service and the firewall rule and
  keeps `C:\ProgramData\Steward`, so delete that folder yourself if you want your data gone.
- **Logs** are in `C:\ProgramData\Steward\logs` if it won't start.
- Reading receipt photos, PDF receipts, PDF statements and W-2s isn't in the installer yet (it
  needs Tesseract and Poppler). Import statements as OFX, QFX or CSV instead.

#### Windows with Python (run it yourself)

1. Install **Python 3.12 or newer** from https://www.python.org/downloads/. On the first screen of
   the installer, tick **Add python.exe to PATH**.
2. Get Steward: on the GitHub page press **Code > Download ZIP** and unzip it somewhere like
   `C:\Steward` (or `git clone https://github.com/soundmanj2005/steward.git` if you have Git).
3. Optional for now: in that folder, copy `.env.example` to a new file named `.env` and fill in
   any keys you have. You can come back to this.
4. Double-click **`run.bat`**. The first start takes a minute or two while it creates a `.venv`
   folder and installs what Steward needs. Leave the window open; closing it stops Steward.
5. Open http://127.0.0.1:8000 in your browser.

Reading receipt photos, PDF receipts, PDF statements and W-2s needs Tesseract and Poppler, which
are hard to set up on Windows. Everything else works without them; import statements as OFX, QFX
or CSV instead, or run Steward in Docker, which includes both.

**macOS and Linux**

1. Make sure you have Python 3.12 or newer (`python3 --version`).
2. Optional, for reading receipts, PDF statements and W-2s: install Tesseract and Poppler
   (`brew install tesseract poppler` on macOS, `sudo apt install tesseract-ocr poppler-utils` on
   Debian or Ubuntu).
3. Download and start it:
   ```bash
   git clone https://github.com/soundmanj2005/steward.git
   cd steward
   cp .env.example .env   # optional for now: Plaid keys, SMTP, etc.
   ./run.sh
   ```
4. Open http://127.0.0.1:8000. Press **Ctrl+C** in the terminal to stop it.

On macOS and Linux, `PORT=8001 ./run.sh` starts it on another port if 8000 is taken.

**Updating:** stop Steward, then `git pull` (or download the ZIP again and copy your `data`
folder and `.env` into the new folder). Delete the `.venv` folder so the next start installs any
new requirements, then start it again. Your data lives in `data/` and isn't touched.

### Option 2: Docker on a home server or NAS

Every push to `main` builds a Docker image with GitHub Actions and publishes it to GitHub
Container Registry as `ghcr.io/soundmanj2005/steward:latest` (amd64 and arm64).

1. Make a folder and download the compose file and settings template:
   ```bash
   mkdir steward && cd steward
   curl -O https://raw.githubusercontent.com/soundmanj2005/steward/main/docker-compose.yml
   curl -o .env https://raw.githubusercontent.com/soundmanj2005/steward/main/.env.example
   ```
2. Edit `.env`. Set `STEWARD_PASSWORD` (12+ characters, required). Add your Plaid keys now or
   later. You don't need `TZ`: Steward picks up your browser's time zone.
3. Start it:
   ```bash
   docker compose up -d
   ```
4. Open `http://<server-ip>:8090` and sign in with that password.

Your data is kept in the `data/` folder next to `docker-compose.yml`. Back it up.

- **Updating:** `docker compose pull && docker compose up -d`.
- **Pin a version:** each tag like `v1.0.0` is also published as `:1.0.0`. Put that in place of
  `:latest` in `docker-compose.yml` to stay on it.
- **Logs:** `docker compose logs -f steward`.
- **User:** Steward runs as a regular user, not root: user and group `568` unless you set `PUID`
  and `PGID`. When the container starts it hands the `data/` folder to that user, including files
  an older version created as root, so updating needs nothing from you. If you start it with
  `user:` (or `docker run --user`) instead, give the folder to that user first with
  `chown -R UID:GID data`. `PUID=0` keeps the old run-as-root behaviour.

Don't forward the port on your router. To reach Steward away from home use a VPN such as
Tailscale or WireGuard.

### Option 3: Unraid

Steward is in Unraid's Community Applications.

1. Open the **Apps** tab, search for **Steward** and press **Install**.
2. Set **Password** (12+ characters). Leave port **8090** and the data path
   `/mnt/user/appdata/steward/data` unless you want them elsewhere.
3. Optional: under **Show more settings**, add your Plaid keys, the Anthropic key, SMTP details and
   a backup passphrase. You can add them later with **Docker > steward > Edit**.
4. Press **Apply**, then open `http://<your-unraid-ip>:8090` (or click the Steward icon on the
   **Docker** tab and pick **WebUI**).

Unraid passes its own time zone to the container; to use a different one, pick it under
**Settings > Time zone** in Steward.

- **Updating:** on the **Docker** tab, press **Check for updates**, then **apply update** next to
  Steward.
- **Back up** `/mnt/user/appdata/steward` (the Appdata Backup plugin works), or set a backup
  passphrase for nightly encrypted backups.

<details>
<summary>Without the Apps tab (manual template)</summary>

1. Copy the template onto the flash drive (from the Unraid terminal):
   ```bash
   wget -O /boot/config/plugins/dockerMan/templates-user/my-steward.xml \
     https://raw.githubusercontent.com/soundmanj2005/steward/main/unraid/steward.xml
   ```
2. **Docker > Add Container**, pick **steward** under Template, then follow steps 2 to 4 above.

</details>

### After it's running

1. **Sign in** and accept the disclaimer.
2. **Check your time zone** under **Settings > Time zone**. It's set automatically from the browser
   you open Steward in; you can pin a different one there. Steward uses it for "today", the daily
   sync hour, bill due dates and the digest.
3. **Add yourself** under **Settings > People and sign-in** and, if you like, turn on two-step sign-in (Profile > Password and recovery). From then
   on everyone signs in with their own name, and `STEWARD_PASSWORD` is no longer used.
4. **Get a free license key** and activate it under **Settings > License**
   (see [Getting a license key](#getting-a-license-key)).
5. **Load demo data** to look around, or **link your banks**. [Your first hour](#your-first-hour)
   walks through the rest.

### Settings you can put in .env

Change `.env` (or the container's settings on Unraid), then restart Steward.

| Setting | What it does |
|---|---|
| `STEWARD_PASSWORD` | Sign-in password. Required (12+ characters) in Docker until you add people under **Settings > People**. |
| `STEWARD_USERNAME` | Optional username to go with the password. |
| `PLAID_CLIENT_ID`, `PLAID_SECRET`, `PLAID_ENV` | Plaid keys for linking banks. `sandbox` for practice, `production` for real accounts. Optional: you can also set them under **Settings > Bank connections**. Keys set here are saved in the data folder at start and show in the app. |
| `TZ` | Optional. Used only if you choose "From the host" under Settings > Time zone; normally Steward uses your browser's time zone. |
| `STEWARD_SYNC_HOUR` | Hour (0 to 23) for the daily sync. Default 6. |
| `RENTCAST_API_KEY` | Free key for monthly home value estimates. |
| `STEWARD_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_FROM` | Email for alerts, the monthly digest and password reset codes. |
| `ANTHROPIC_API_KEY` | Turns on **Ask** (you can also paste it in Settings). |
| `STEWARD_BACKUP_PASSPHRASE`, `STEWARD_BACKUP_DIR`, `STEWARD_BACKUP_KEEP` | Nightly encrypted backups, where they go and how many to keep. |
| `STEWARD_CORS_ORIGINS` | Browser apps allowed to call the read-only API. |

### Moving to another machine

Stop Steward on the old machine and copy its whole `data/` folder into the new one's data folder
(on Unraid, `/mnt/user/appdata/steward/data`) before starting it there. The database, encryption
key and API token travel together; the database can't be read without the key. If you activated
a license key, remove it under **Settings > License** on the old machine first.

### If something goes wrong

- **The container stops right after starting:** check its log. "STEWARD_PASSWORD must be set" means
  the password is missing or shorter than 12 characters.
- **`run.bat` says Python isn't found:** reinstall Python and tick **Add python.exe to PATH**, then
  open a new window.
- **The page won't load:** on your own computer use `127.0.0.1:8000`, not the server port; on a
  server use port `8090` and the server's IP address.
- **Forgot your password:** use **Forgot your password?** on the sign-in page, if you set up an email or
  security questions first (see [Resetting a forgotten password](#resetting-a-forgotten-password)).
- **Locked out of the only owner account:** stop Steward and run `python -m app.users reset <name>`
  on the server (in Docker: `docker exec -it steward python -m app.users reset <name>`). Without
  personal sign-ins, `python -m app.users reset-shared` forgets a password set in Steward and goes
  back to `STEWARD_PASSWORD`.
- **Link a bank fails:** open **Settings > Bank connections** and press **Test connection**. It tells you
  if Plaid rejects the keys; the secret must be the one for the environment you picked.

## How to use Steward

### Your first hour

1. **Open Steward and sign in.** On your own computer that's http://127.0.0.1:8000; on a home
   server it's `http://<server-ip>:8090`, where you sign in with the `STEWARD_PASSWORD` (and
   `STEWARD_USERNAME`, if you set one) from `.env`. Read the disclaimer and press **I understand and agree**.
   Tick **Do not show this again** if you don't want to see it each time.
2. **Look around with demo data (optional).** **Accounts > Load demo data** fills Steward with 13
   months of made-up accounts so every chart has something in it. **Remove demo data** on the
   same tab clears it before you add your own.
3. **Link your banks.** Paste your Plaid keys under **Settings > Bank connections** (see
   [Linking real banks](#linking-real-banks)), then **Accounts > Link a bank** and sign in to each bank in Plaid's window. Steward
   pulls your accounts and transactions and rebuilds your past balances so the net worth chart has
   history on day one. For a bank Plaid can't reach, use **Accounts > Import a statement** with an OFX, QFX,
   CSV or PDF statement from the bank's website.
4. **Add what banks don't know about.** Under **Accounts > Add a house, car or other asset**, add your house (its value can update
   itself monthly with a free RentCast key), cars, other assets and any debts that aren't linked.
5. **Clean up categories.** Open **Transactions**, sort out anything in the wrong category, and
   tick **also make a rule** so the same merchant is categorized that way from now on. Rules,
   custom categories and subcategories live under **Settings**.
6. **Set budgets.** **Budgets > Monthly > Fill from last 3 months** starts every category at
   what you actually spend. Adjust the numbers from there. Add **Sinking funds** for yearly
   costs and **Goals** for things you're saving toward.
7. **Add your bills.** **Bills > Add a bill** with the amount, due date, the account it's paid
   from and the website where you pay it. Give it match text (for example `duke energy`) and it
   marks itself paid when that payment arrives.
8. **Switch on what you need.** Open **Settings** from the profile button at the top left.
   Turn on **Business** if you have a side business or self-employment income, turn off
   anything you won't use, and set up alerts (phone push through ntfy, or email).
9. **Lock it down.** Add yourself and anyone in your household under **Settings > People and
   sign-in** with two-step sign-in, and set a backup passphrase under **Settings > Backups**.
10. **Put it on your phone.** See [On your phone](#on-your-phone).

### Your money routine

- **Every day (or whenever you open it):** Steward syncs on its own at 6am. Glance at the
  **Dashboard** and the bell for alerts: low balances, large purchases, budgets near their limit,
  bills due in 3 days and price increases.
- **Every week:** on **Transactions**, recategorize anything that landed in the wrong place,
  match receipts, and tag business spending. Check **Bills** for what's coming up and
  the **Plan** tab's cash flow forecast for any low day ahead.
- **Every month:** compare spending with your budgets, then on **Reports > Statements** read the
  income statement and balance sheet. Reconcile each account against its bank statement
  (**Accounts > Reconcile**) and close the month so its numbers can't change by accident. The
  monthly email digest sums it up if you turned it on.
- **Every quarter:** if you run a business, the **Estimated taxes** card on the **Business** tab shows
  the payment due and when.
- **Every year:** upload W-2s and 1099s to **Documents**, press **Download year-end package** on
  **Business** for your accountant, and look at **Debt** and **Plan** to set next year's goals.

Not sure where something is? **Ask** can answer questions like "how much did we spend eating out
this year?" if you've added an Anthropic API key (see [Ask Steward](#ask-steward)).

## Getting a license key

**Everyone can get a free license key.** It covers personal and other noncommercial use:
yourself, your household, hobby projects, study, charities and schools. That includes tracking the
income, expenses, mileage and taxes of your own side business on the **Business** tab. It does not
cover making money from Steward itself, such as selling it or offering it as a service. That isn't
allowed with or without a key, and no commercial licenses are offered at this time. See
[License](#license).

**The quick way, inside Steward:** open the profile button at the top left, then
**Settings > License**. Under **Get a free key**, enter your name and email, tick the box to agree
to FlexTek's Terms of Service and Privacy Policy, and press **Get my free key**. Steward gets the
key from FlexTek and turns it on right away, with no email to wait for. It shows the key once so you
can keep a copy. One key per email: if yours already has one, paste it under **Already have a
key?**. To manage the key online later, use **Forgot password** at
https://licensing.soundmanj.xyz/account to set a password.

**Or get it from the FlexTek licensing site** at **https://licensing.soundmanj.xyz**:

1. Go to https://licensing.soundmanj.xyz and press **Sign up** (or go straight to
   https://licensing.soundmanj.xyz/account and press **Create an account**).
2. Enter your name, email and a password, then click the confirmation link FlexTek emails you.
   An account has to confirm its email before it can get a key.
3. Sign in and press **Get my license key**. Copy the key (it starts with `FLX-`) and keep it
   somewhere safe, such as your password manager.
4. In Steward, open the profile button at the top left, then **Settings > License**. Paste the
   key and press **Activate**.

Steward checks the key with the licensing server once, then keeps working offline and renews
quietly about once a day. If the server can't be reached for a while, Steward keeps running until
the lease runs out (two weeks by default) and then asks to reconnect.

- **Lost your key?** Sign in at https://licensing.soundmanj.xyz/account and replace it. The old
  key stops working.
- **Key about to expire?** Nothing to do. Free keys renew by themselves: in the key's last 30 days
  (or after it runs out), Steward's daily check-in with FlexTek extends it another year, and the
  same key keeps working. You can also sign in at the licensing site and press **Renew my license**.
- **Moving to a new server?** Remove the license under **Settings > License** on the old one first.
  That frees its machine slot so the key can be activated on the new one.

Installs without a key never contact the licensing server, unless you press **Get my free key**
under Settings > License (that sends your name, email and this server's host name to FlexTek).

## Linking real banks

1. Create a free Plaid account at https://dashboard.plaid.com and copy your keys from
   **Developers → Keys**.
2. In Steward, open **Settings > Bank connections**, paste the client ID and secret, pick the
   environment and press **Check and save**. Steward asks Plaid whether the keys work before it
   saves them, and stores the secret encrypted in the data folder.
3. Leave **Sandbox** to practice with Plaid's fake banks (username `user_good`, password
   `pass_good`). Switch to **Production** with your production secret once you want your real
   accounts. Plaid's free Limited Production tier covers a handful of items, which is plenty for
   one household.
4. **Accounts → Link a bank**. No restart needed.

**Test connection** on the same card checks the keys already saved (including ones copied from
Docker) with Plaid at any time, without retyping the secret or changing anything.

**Keys in Docker, Unraid or `.env` instead.** `PLAID_CLIENT_ID`, `PLAID_SECRET` and `PLAID_ENV` still
work. At start Steward copies them into its data folder, so they show under Settings and keep
working if the container is recreated without them. The most recent change wins: keys you save in
the app stand across restarts, until you change the Docker values, which then replace them.
**Go back to the Docker keys** in Settings drops the app's keys and uses the Docker ones again.

**Linking the same bank twice.** Plaid gives each new connection fresh account IDs, so
Steward compares the bank plus each account's type and last 4 digits. If everything you
picked in Plaid is already linked, Steward adds nothing and removes the new connection at
Plaid so it isn't billed twice. If only some accounts are repeats (you added a new card at a
bank you already linked), the new ones are added and the repeats are skipped. When a bank
stops updating, use **Reconnect** on its account instead of linking it again.

If accounts were linked twice before this check existed, the Accounts tab shows a
**Merge duplicates** box. It keeps the first connection, removes the double-counted
copies of transactions (keeping any category, note, split or receipt you set on either
copy), moves over transactions only the extra copy had, points bills, goals and rules at
the kept account, and removes connections left empty at Plaid.

Steward signs you in on its own sign-in page, a normal username and password form that
password managers can fill. Until you add yourself under **Settings > People** (see
[People, roles and two-step sign-in](#people-roles-and-two-step-sign-in)), that page asks only
for the `STEWARD_PASSWORD` from `.env`. Set `STEWARD_USERNAME` too and it asks for a username and
password. Scripts can still send them with HTTP Basic auth.

## Your house, car and other assets

On **Accounts → Add a house, car or other asset**, enter what it's worth today, when you
got it, and a yearly change (+3% for a house, -15% for a car are the defaults). The
value then moves on its own between your updates, counts toward net worth, and gets
history back to the owned-since date. **Update value** re-anchors it whenever you know
better. You can also add a debt that no bank reports, such as a family loan.

**Home values.** Zillow no longer offers a public API, so Steward uses RentCast instead.
Get a free key at https://app.rentcast.io/app/api, put it in `.env` as
`RENTCAST_API_KEY`, then add your home with its address and leave the value blank. It is
estimated right away and re-estimated every 30 days (one lookup per home per month,
well inside the free plan). Typing your own value switches that home to manual so your
number is never overwritten; **Get estimate** switches it back.

The "Where your money sits" chart leaves the house and cars out by default, since they
dwarf the cash accounts. **Include house & car** puts them in.

## Income vs spending vs savings

Pick **Day, Week, Month, Quarter, Year, 2 years, 5 years, All time**, or **Custom** for
any two dates. Bars are grouped automatically (by day for short ranges up to by year
for long ones), or choose day, week, month, quarter or year yourself. Totals and savings
rate for the whole range sit above the chart, and **View as table** gives the numbers.

## Budgets

The **Budgets** tab sets a monthly amount per category and tracks it live from your
categorized transactions. Re-categorize a transaction (or add a rule) and it moves to
the right budget immediately. **Fill from last 3 months** starts each category at what
you actually spent on average, rounded up to $10, so you only have to adjust. Each bar
shows spent vs budget with a tick for today's point in the month. Red means over, amber
means 90% used. Click a category to see its transactions. Step back through past months
with the arrows.

## Sinking funds (car insurance, tires, a vacation)

Budgets > **Sinking funds** is for costs you know are coming: set a target, the date you need it
by, how often it repeats, and (optionally) the category it pays for. Steward works out how much to
set aside each month and shows each fund's balance, progress, and whether you're on track.

- **Money in:** type what you put aside, use "Record this month's $X" to log every fund's monthly
  amount at once, or link a transfer to savings.
- **Money out:** link the purchase the fund paid for, from the fund's own list or with **Fund** next
  to Split on any transaction. The transaction keeps its category, so it still shows in spending.
  With "Keep purchases paid from this fund out of my monthly budgets" on (the default), it doesn't
  count against that month's category budget, since you saved for it.
- A repeating fund rolls to its next due date once the date passes, and any leftover carries over.
- An alert (under the budget alert switch) warns when a fund due within 45 days is behind.

### Spending periods (Christmas, trips, birthdays)

What used to be "event budgets" is now part of sinking funds: tick **It has a spending period**
on a fund (or press **🎄 Set up Christmas**, Nov 1 to Dec 31) and the fund saves until the period
starts, then everything you tag to it during the period comes out of its balance. Event budgets
you already had were turned into sinking funds automatically, already funded with their total.

- **Getting purchases onto it:** tap "+ Christmas 2026" under any purchase on the Transactions
  tab (you can count just part of it, e.g. $40 of a $120 Target run, and say who it was for);
  press **Review** to go through purchases in the dates that look like gift shopping; add a rule
  like "store contains Amazon" to pick them up automatically after every sync; or record cash.
  A purchase you take off stays off. Business purchases are never added by rules.
- **People and gift lists:** an optional amount per person, gift ideas with a price, and a tick
  when each is bought. The totals show what's still on the lists and what that leaves.
- **Progress:** spent, left, a "today" marker on the bar, how much a day is left, a dashboard card
  while it's running, and an alert at 90% and when it goes over (the budget alert switch).
- **Monthly budgets:** spending on an event is left out of the monthly category budgets, so
  Christmas shopping doesn't blow the Shopping budget. Untick it on the event to count it in both.
  (Split transactions are left to their split.)
- **Next year:** a repeating fund rolls over when the period ends. What was spent becomes one line
  in the fund's history, the leftover carries over, and the period is copied to next year with the
  same people, amounts, rules and unbought ideas.

## Bills

The **Bills** tab keeps each bill you pay: name, category, amount (leave it blank if it varies), how often it repeats (weekly to yearly), a due date, the website you pay it on, which account pays it, whether autopay is on, and notes. Pick any due date for the bill and Steward works out every due date after it.

Each bill has "matches payments containing" text (filled in from the name, e.g. `xfinity`). When a transaction with that text shows up, the bill is marked paid for that cycle, and the payment is put in the bill's category so it counts toward that budget. Bills not paid show as due soon, due today or overdue (autopay bills show "autopay pending" instead of overdue). **Pay** opens the bill's website in a new tab. Steward stores only the web address, never logins.

**Mark paid** handles everything the automatic match misses. Pick the transaction that paid the bill (best guesses near the due date come first, or search all payments), and that payment is linked to the bill and moved into its category. Or choose **Not in my transactions** to record a cash, check or money order payment with its date, amount and a note. Either one marks that due date paid, and **Undo paid** (or Remove in the payment history) takes it back without changing your transactions.

"Found in your transactions" lists payments to the same place at a steady amount in at least 3 of the last 6 months, with **Add** to turn one into a bill.

## Settings and feature switches

**Settings** has a switch for every optional feature: budgets, bills, subscriptions, savings goals, receipts, investments, assets, alerts, milestones, the health score, the cash flow forecast, debt, Trends, business tracking, taxes, credit watch, mileage, the go-independent planner,
documents, statement import, the monthly digest and Ask Steward. Turning one off hides its tab, cards and alerts and stops its background work; its data stays, so turning it back on picks up where it left off. Settings opens from the profile button at the top left, which also holds your sign-in options and Sign out. Categorization rules also live there (see [Rules and split transactions](#rules-and-split-transactions)).

## Savings goals

**Budgets → Goals** tracks targets like an emergency fund. A goal follows either an account's balance (link it to your savings account) or deposits you record by hand. Each shows progress, what you need to save per month to hit the date, what you've actually saved per month over the last 3 months, and when you'll get there at that pace.

## Subscriptions

On the Bills tab, **Subscriptions and recurring charges** lists every merchant that charges on a steady schedule (weekly, monthly, quarterly or yearly) with its yearly cost, next charge and any price change. Mark one **I cancelled it** and Steward alerts you if it charges again; **Not a subscription** hides it. Bills whose amount changes every month (electric, water) never count as price increases.

## Trends

**Reports → Trends** shows everything that repeats in your money, not just subscriptions: paychecks and
client payments coming in, plus rent or mortgage, loan payments, utilities, insurance and subscriptions
going out. Each one shows how often it happens, the usual amount (and the range when it changes, like an
electric bill), what it works out to per month, the next expected date and whether the amount is creeping
up. The totals show recurring money in, recurring money out and what's left each month. Below that is a
list of everything expected in the next 30 days, and a 12-month spending chart split into the recurring
part and everything else, with each category compared with its own normal. Payments arriving on a card
or loan and transfers between your own accounts are left out so nothing counts twice. Anything marked
**Not a subscription** on the Bills tab stays hidden here too.

## Compared with people your age

**Reports → People my age** lines your household up against households your age in the Federal
Reserve's 2022 Survey of Consumer Finances: net worth (with roughly where you rank, e.g. "more than
about 67% of households 35 to 44"), income and retirement savings against the median and average for
your age group, and cash, debt and savings rate against all-ages figures or common guidelines where
the Fed doesn't publish an age breakdown. Survey dollars are raised for inflation to 2024 dollars.

**Retirement savings** also gets Fidelity's rule of thumb for your exact age (about 1x your salary by 30,
3x by 40, 6x by 50, 8x by 60, 10x by 67), what your W-2 says you put into your 401(k) as a share of pay, and the
list of accounts counted, so a missed 401(k) or IRA is easy to spot. The same summary sits on the Dashboard.

Add your **ZIP code** on your Profile and income is also compared with your state: your state's median
household income (Census ACS 2023) and an estimate for your age group there (the national median for your
age scaled by how your state compares with the nation). The ZIP code is matched to a state on your server by
its first three digits. Net worth, retirement savings and debt aren't published by state, so those stay national.

The age comes from the birth year on your **Profile** (profile menu, top left). Each person who signs in
sets their own, so everyone sees the comparison for their own age; the money is the household's, the
same way the survey counts it. The benchmark tables ship with the app (`app/peers.py`, sources listed
on the page), so nothing about you is sent anywhere. Turn it off with the "Compare with people your
age" switch in Settings.

## Alerts

Steward checks after every sync and raises an alert (the bell) when a checking or savings balance drops below your level, a single purchase is large, a budget hits 90% or goes over, a bill is due in 3 days or overdue, a category runs well above normal, a subscription is new or goes up, or a goal or net worth milestone is reached. Each event alerts once.

To get them on your phone, install the free [ntfy](https://ntfy.sh) app, subscribe to a topic name nobody could guess, and paste its address (e.g. `https://ntfy.sh/steward-8f3kq2`) under Settings > Alerts. For email, set `STEWARD_SMTP_HOST`, `STEWARD_SMTP_PORT`, `STEWARD_SMTP_USER`, `STEWARD_SMTP_PASSWORD` (and optionally `STEWARD_SMTP_FROM`) in `.env`; a Gmail app password works. The first check after installing never pushes, so you don't get a burst of old news.

## Financial health score and milestones

The dashboard's **Financial health** card scores you 0 to 100 from four parts (25 each): savings rate (20%+ is full marks), emergency fund (6 months of spending), mortgage and loan payments as a share of income (20% or less), and bills paid on time over the last 6 months, with tips for the weakest parts. **Net worth milestones** shows the targets you've passed and how close the next one is; set your own amounts in Settings.

## Receipts

On the **Transactions** tab, **Upload receipts** takes photos or PDFs (up to 20 at a time; on a phone it offers the camera). Steward reads each receipt's store, date and total, then:

- attaches it automatically when exactly one payment has that exact total within 5 days of the receipt date (card charges often post a day or two later);
- otherwise offers the likely transactions, including restaurant charges up to 30% over the receipt for the tip, and you pick one. "Find match" also searches every payment by name.

Open a receipt to see it full size, correct the store, date or total, add a note, change or remove the match, or keep it with **No transaction (paid cash)**. Each transaction shows a Receipt link to view its receipt, or "+ Receipt" to attach one straight to it.

Receipts are stored in `data/receipts` (backed up with the rest of `data/`). Photos are re-saved as JPEG, which keeps them upright and strips metadata such as GPS location. Reading receipts uses Tesseract and Poppler, which the Docker image installs. Running outside Docker, install `tesseract-ocr` and `poppler-utils`; without them uploads still work and you type the details.

## Investments

The **Investments** tab shows total value over time, gain against what you paid (cost
basis), a breakdown by type (stocks, ETFs, mutual funds, bonds, crypto, cash) and every
holding with shares, price, value, gain and share of your portfolio.

- **Linked brokerages and 401(k)s** share their holdings through Plaid's Investments
  product, which Steward requests whenever you link. Accounts you linked before this
  version need **Unlink** and link again to grant it. Some 401(k) plans don't report
  cost basis, so their gain shows "—".
- **Accounts Plaid can't reach** (a crypto exchange, an old plan): create the account
  on the Investments tab and add holdings by ticker and share count. Prices refresh daily
  from Yahoo Finance's public quote feed; crypto uses tickers like `BTC-USD`. If a ticker
  can't be priced, type the price in.

## Cash flow forecast

The **Plan** tab shows your checking balance for the next 30, 60 or 90 days (or all your
cash accounts together), and the dashboard shows the next 30. It starts from today's
balance and adds:

- paychecks and other income Steward finds repeating in your history (same payer, steady
  amount, on a monthly, twice-monthly, every-two-weeks or weekly schedule);
- every bill on the Bills tab, on its due dates (bills paid from a credit card are left
  out, since that money leaves checking when the card is paid);
- your next estimated tax payment, if the Taxes card says you owe one;
- everyday spending (groceries, gas, eating out) at your average daily rate over the last 90 days;
- one-off items you add yourself, like a tire replacement or a tournament paycheck.

Set the **cushion** you never want to go under. If the line crosses it, the card turns
amber and says the first day it happens, and an alert goes out as soon as the next 30 days dip under it. The list
under the chart shows every event and the balance after it, so you can see which bill causes the dip.

## Business vs personal

The Business tab is opt-in: turn on **Business** under Settings > Features to show it, along with
the Tax helper and Mileage switches that live on it. New installs start with it off. An install
that already has a business or business-tagged transactions keeps it on after updating.

For a consulting business or any side work, add each business under **Business**. Tag a transaction to a
business from the Transactions tab (with "also do this for every charge from this merchant"),
or with a rule. With **Keep business out of personal reports** on (the default), business
charges no longer count in your budgets, spending chart or unusual-spending alerts.

Each business gets a profit and loss for the year: income, expenses by
Schedule C line (meals at 50%), net profit by month and against the same months last year,
and **Download CSV** for your bookkeeper.

## Taxes

The **Taxes** card on the Business tab estimates what you owe on self-employment income
(1099 work) and when. Enter your filing status, W-2 wages, what your employer already
withholds and your state rate once; Steward works out self-employment tax, income tax on
the business profit (after the 20% qualified business income deduction where it applies) and the
state amount, then splits it into the four quarterly payments with their due dates
(April 15, June 15, September 15, January 15, moved to Monday when they land on a weekend).

Payments to the IRS (`IRS USATAXPYMT`, `EFTPS`, `1040ES`) are found in your transactions
automatically; add any others by hand. Each quarter shows as paid, short, due soon or
upcoming, and an alert goes out a week before a payment is due.

**Year-end package** downloads a zip for your accountant: a summary page, a Schedule C
CSV per business, every business transaction, your estimated payments and your
deductible personal expenses (charitable gifts, medical, mortgage interest).
It is an estimate built from 2026 federal tables, not tax advice; your accountant has the last word.

## Mileage and per diem

The **Mileage** card on the Business tab logs every business trip: date, business, purpose
(a client visit, a gig), from and to, miles, round trip, and parking and tolls.
Places you've driven before fill in, and **Repeat** copies a trip you make every week. Steward
values the miles at the IRS standard rate for that year (72.5 cents for 2026, 70 for 2025;
change it in the card if the IRS publishes a new one) and adds them to the business's profit
and loss as Schedule C car and truck expenses, so they flow into the Taxes estimate.

For overnight trips (a conference or a tournament weekend) add a **per diem**: dates, place and the daily meals and
incidentals rate (the federal rate is $68 for most of the country; look up the city at gsa.gov).
First and last days count at 75%, and meals are 50% deductible, the same as the IRS rules.
If you also tag gas and car repair charges to the business, the card warns you: you take the
standard rate *or* actual costs, not both. **Download CSV** gives the IRS-style log, and the
year-end tax package includes it.

## Going independent

The **Go independent** card at the top of the Plan tab answers "could I leave my job and run
my business full time?" It starts from your W-2 wages (from the Taxes setup), your spending over
the last 12 months and your cash, and adds what the job pays you that doesn't show on a paycheck:
the employer's share of health insurance, the 401(k) match, and the half of Social Security
and Medicare your employer covers. On the other side it works out what you'd pay yourself:
self-employment tax, your own health plan (deductible), a solo 401(k) and business overhead.

From that it shows:

- **What the business has to bring in** each year to take home the same as now, and that as an hourly rate
  at your billable hours and a day rate.
- **Runway**: how many months your cash lasts with no business income, and with what the business earns now.
- **Where you are**: the business's last 12 months against that target, and a chart of your cash month by month.
- A short checklist (an emergency fund for your target months, health insurance lined up, estimated taxes set up).

Every number can be changed in the card's **Assumptions**. It's a planning estimate, not tax advice.

## Documents

The **Documents** tab is a vault for tax forms (W-2, 1099, 1098), insurance policies, contracts,
certifications and IDs. Upload PDFs, photos or office files (several at once), pick a type, year
and an expiry date, and search or filter them later. Files are kept in `data/documents` next
to the database, and the encrypted backup includes them.

Anything with an expiry date (a policy, a contract, a professional license, a passport) raises an
alert ahead of time (30 days by default, set per document) and again when it has expired, through the usual bell, ntfy or email.
During tax season a **Tax forms checklist** lists the forms you should expect (a W-2 if you have
wages, a 1099 from each payer who paid you $600 or more, a 1098 if you have a mortgage) and ticks
off the ones you've uploaded. The year-end tax package includes that year's forms.

## Your W-2

Top of the Documents tab. **Read a W-2** takes the PDF from Workday/ADP or a phone photo, reads it
on your own server (pdftotext for PDFs, Tesseract for photos and scans, both already in the Docker
image), and shows every box for you to check before anything is saved. **Type it in** does the same
from a blank form. Nothing is sent outside Steward and no AI key is used.

- Never kept: your Social Security number (blanked out of the text before it's looked at), your name
  and address, the text read from the form, and the uploaded file (deleted once read). Tick "keep the
  file in the Document vault" if you want a copy there.
- Kept: the year, employer, employer ID and the dollar boxes (1-11, 12 with codes, 13, 15-20).
  Ask Steward can read the amounts but not the employer ID.
- **Use your W-2 in the rest of Steward** shows each change, current value next to the new one:
  Tax helper W-2 wages (box 1), Social Security wages (box 3, which sets how much Social Security tax
  the business still owes) and state rate (box 17 / box 16); planner salary (box 5 plus your health
  premium), 401(k) % (box 12 D, E, G, S, AA, BB, EE / gross) and what your employer pays toward
  health insurance (box 12 DD / 12, less your share).
- **Where your pay went** walks gross pay down to what should have reached your bank, and compares it
  with the paycheck deposits Steward found that year.
- The year-end tax package adds a W-2 totals table, and the tax-forms checklist counts a saved W-2.

Switch: Settings > W-2 import (needs the Document vault).

## Importing statements

For banks Plaid can't link (some credit unions, an old account), **Import a statement** on the
Accounts tab reads:

- **OFX / QFX** (Quicken or Money download): the best choice, with exact dates and IDs.
- **CSV**: works with most banks' downloads. Steward finds the date, description and amount
  columns (or separate debit and credit columns) on its own.
- **PDF**: text PDFs from a bank's website usually work; scanned statements don't. Needs
  `pdftotext`, which the Docker image has.

You see a preview first: pick the account (or make a new one), flip the signs if a card statement
reads backwards, and untick any rows. Transactions already in Steward are spotted and skipped, so
importing overlapping statements is safe. Imported rows are categorized by your rules like any
other, and **Undo** removes a whole import.

## Monthly digest

On the day you choose (the 1st by default) Steward emails a one-page summary of last month: income,
spending and savings, where the money went against the month before, the biggest purchases,
budgets, each business's profit and miles, estimated taxes, bills due in the next two weeks,
subscription changes, goals, documents expiring, your credit score and the independence numbers.
It uses the same SMTP settings as email alerts. **Preview** under Settings > Monthly digest shows
it in the browser, and **Send now** sends it to test.

## Ask Steward

The **Ask** tab answers questions about your money in plain English: "How much did I spend eating out
last month?", "How many business miles have I driven this year?", "Could I leave my job next spring?".
It uses Claude (Anthropic's AI) with tools that read Steward's reports and run read-only
queries on your data, then answers with the numbers it found.

It is off until you add an Anthropic API key, either `ANTHROPIC_API_KEY` in `.env` or pasted under
Settings > Ask Steward (stored encrypted). Pick Claude Opus 5.5 (best answers) or Sonnet 5.5
(faster, cheaper); a typical question costs a few cents. The figures it looks up are sent
to Anthropic's API to answer your question. Bank logins, Plaid tokens, people, passwords and
sign-ins can't be read by it at all: its database connection is read-only and blocked from those tables.
Viewers can ask questions too; only the owner can set the key.

## Debt

The **Debt** tab has two views, **Payoff** and **Credit**. Payoff starts with **What you owe**: the total across every credit card and loan from your
linked and imported accounts, minimum payments, the interest you're paying each month, how much the
total moved in the last 30 days and the last year, card utilization, and the interest you were charged
in the last 12 months. The chart shows what you owe over time (90 days, 1 year or 2 years), and the
table shows each debt with its rate, minimum, 30-day change and when it's paid off if you only pay the
minimum. The mortgage is left out unless you tick **Include mortgage**.

### Debt payoff planner

Below that, the planner lists your credit cards and loans with their interest rate and minimum
payment (filled in from typical values; change them to what your statements say). Enter
how much extra you can put toward debt each month and Steward compares:

- **Avalanche**: extra money goes to the highest interest rate first (least interest paid);
- **Snowball**: extra money goes to the smallest balance first (quickest wins);
- **Minimums only**.

You see the debt-free date, total interest and the order each debt is paid off for each one, and
the chart shows the balance falling month by month. When a debt is paid off, its minimum rolls into the next one.
The credit card utilization bar shows how much of your limits you are using (under 30% is good, under 10% is best).

## Credit watch

There is **no free API for your own credit score or report**. The credit bureaus sell
that data only to approved lenders and to paid monitoring services, so Steward can't
pull it on its own. **Debt → Credit** gives you two ways in:

- **Add a score** by hand from Credit Karma, your card's free FICO score, or myFICO,
  for each bureau. Steward charts them and shows the change from last time and from a year ago.
- **Import CSV** of report items (`kind,bureau,name,date,detail`, where kind is inquiry,
  account, collection, public_record or address). New items you didn't already know
  about raise an alert, which is how you catch a credit pull you didn't make. Mark each one
  as known, or as "not me" to remember to dispute it.

Get your full reports free every week at [annualcreditreport.com](https://www.annualcreditreport.com).
For automatic pulls, `app/credit.py` has a `CreditProvider` class: write a small
subclass for a service you pay for, add it to `PROVIDERS`, and set
`STEWARD_CREDIT_PROVIDER` to its name. The daily sync will then fetch scores and items
on its own, and they appear on the same charts and raise the same alerts.

## Bookkeeping: reconcile, transfers, statements and month-end close

**Reconcile an account.** On Accounts, press Reconcile next to a bank or card. Type the
statement's closing date and ending balance (for a card, what you owe), then tick each
transaction the statement lists, or press "Tick all posted". The difference shows what's
left to explain; at $0.00 Steward matches the bank to the penny. A difference that won't go
away usually means a missing transaction (sync or import the statement) or a doubled one,
which is flagged "possible duplicate". The first time, also enter the statement's start date
and beginning balance; older transactions are taken as already matching. After that each
statement starts from the last one's ending balance. The last reconciliation can be undone.

**Transfers aren't spending.** Transfer, Credit Card Payment and Investments were always kept
out of income and spending. Steward now also pairs the two sides itself: when an amount
leaves one of your accounts and the same amount reaches another within 4 days, both sides
become a Transfer (or Credit Card Payment, or Investments) on each sync and import. Clear
pairs are matched automatically; ones that could be a coincidence appear under "Possible
transfers" on the Transactions tab for a yes or no. Loan payments are left alone, since part
of each is interest.

**Reports → Statements.** The income statement is a month's profit and loss: each income and
expense category, the month before, the 12-month average, net income and savings rate, with
money moved between your accounts listed apart. The balance sheet lists each account and
asset at the month's end beside the month before, plus net worth at every month-end for the
year.

**Yearly statements.** Switch Statements from Monthly to Yearly (12 months) and pick a date.
The income statement then covers the 12 months ending that day (Nov 29, 2025 to Nov 28, 2026
for Nov 28, 2026) beside the 12 months before, with the change, a per-month average and each
month's income, expenses and savings rate. The balance sheet compares that day with the same
date a year earlier and lists net worth at each month-end in between. The arrows step a year
at a time; Steward remembers which view you used last.

**Month-end close.** Closing a finished month locks it inside the database: its transactions
can't be re-categorized, split, re-dated or deleted, by you, your rules or a bank sync, until
you reopen it (owner only, when sign-ins are on). Notes and reconcile ticks still work.
Renaming or merging a category, unlinking a bank and merging duplicate accounts still reach
closed months, and the close list then shows that a month's totals changed since it was
closed. Statement imports skip rows that fall in a closed month.

## Your own categories

Every category dropdown (a transaction, a split, a rule, a bill, a new budget) ends with
**+ Add new category…**. Pick it, type a name, and the transaction gets the new category
right away. Settings > **Categories** lists them all, with an Edit button on each:

- **Counts as** Spending (budgets and spending charts), Income (money in), or Transfer
  (money moving between your own accounts, left out of both).
- **Under group** puts it under another category as a subcategory, for example "Camera gear"
  under Equipment. Subcategories show indented in the dropdowns, have their own budgets, and
  on the Business tab use the group's Schedule C line.
- **Rename** moves every transaction, split, rule, budget and bill to the new name. Renaming
  to a name that already exists merges the two (budgets are added together).
- **Remove** moves everything to the category you pick (Other by default). Its subcategories
  become top-level.

Built-in categories can be renamed or removed too. Steward remembers it, so the built-in
merchant guesses and Plaid's categories land on your choice from then on. Income, Paycheck,
Transfer, Credit Card Payment, Investments, Taxes and Other keep their names, since other
parts of the app rely on them.

## Filtering transactions

The Transactions tab has search, category, account and business menus up top, and a
**Filters** button for the rest:

- **Dates**: this month, last month, the last 30 or 90 days, this year, last year, or your own
  From and To dates.
- **Amount**: at least and/or at most a dollar amount. Amounts are compared by size, so
  "$50 to $200" finds charges and deposits of that size. Pair it with **Money out** or
  **Money in** to see only one side.
- **Status**: needs a category, category set by you, pending or posted, cleared, not cleared,
  reconciled, has a receipt or not, split, or has a note.
- **Categories**: tick as many as you like. A group includes its subcategories.

**Flag** (under the amount) marks a transaction to look at later. A **⚑ Flagged (n)** button
then appears next to the filters and shows only those; tap **Flagged** on a transaction again
once you've reviewed it. Flags work in closed months too, since they don't change the books.

Each filter in use shows as a chip under the header; tap its ✕ to drop it, or **Clear all**.
The count line shows how much went out and came in for what's showing, and **Export CSV**
downloads only those transactions. Clicking a category on Budgets or Trends opens this list
with that category (and month) already set, as chips you can change.

## Rules and split transactions

Rules (Settings > **Rules**) can match more than a name now:

- **Match** the name or merchant by *contains*, *starts with*, *exactly* or a regular expression;
- **Only** for one account, money in or money out, and an amount range (e.g. Starbucks under $6);
- **Then** set a category, a business, or both;
- **Priority** decides which rule wins when two match (lower first; otherwise the more specific rule wins).

**Test** shows how many past transactions a rule would change before you save it.
Saving applies it to everything that wasn't set by hand.

**Split** on any transaction divides it into up to 12 pieces, each with its own category
and business: a Costco run that is half groceries and half household, or a Best Buy
charge that is partly a work monitor. The pieces must add up to the total. Budgets, the
spending chart, the business P&L and the CSV export all count each piece separately.

## People, roles and two-step sign-in

Under **Settings > People**, the first person you add becomes the owner and is signed
in straight away. From then on everyone signs in with their own username and password
(`STEWARD_PASSWORD` stops being used). Add others with a role:

| Role | Can |
|---|---|
| Owner | everything, including people, backups and the API token |
| Full access | everything except people, backups and the API token (a spouse) |
| View only | look at every tab and download reports, but change nothing (an accountant) |

Each person can turn on **two-step sign-in** for their own sign-in (see below).
Five wrong passwords in 15 minutes pauses sign-in from that device for 15 minutes.
Passwords are stored as scrypt hashes, and sessions last 30 days from your last visit.

If you are ever locked out of the only owner account, stop Steward and run
`python -m app.users reset <name>` on the server to set a new password and turn off two-step sign-in.

### Two-step sign-in (optional)

Two-step sign-in is **off unless you turn it on**. It works with personal sign-ins and with the
shared `STEWARD_PASSWORD`. Turn it on under **Profile > Password and recovery > Two-step sign-in**,
with either or both of:

- **Authenticator app:** scan the QR code with Google Authenticator, Microsoft Authenticator,
  1Password, Authy or any authenticator app, then type the code it shows.
- **Email me a code:** each sign-in emails a 6-digit code to the email on your Profile (good for
  10 minutes, once). Needs the `STEWARD_SMTP_*` settings; Steward sends a test code before turning it on.

**Send test email** next to Save on the Profile page sends a test to your profile email, so you can
check the mail settings before relying on emailed codes or password resets.

Turning on the first one gives you 8 recovery codes. Each signs you in once in place of a code, if
you lose your phone or email stops arriving; **New codes** on the same card replaces them. Turning
a way on signs out your other devices. Turning one off needs your password. Five wrong codes in
15 minutes pauses sign-in for that account for 15 minutes.

With two-step sign-in on for the shared password, scripts can no longer sign in with HTTP Basic
auth (the password alone isn't enough). The `/api/v1/` API for other apps uses its own token and
isn't affected. Locked out? Stop Steward and run `python -m app.users shared-2fa-off` on the server
(shared password), or `python -m app.users reset <name>` (personal sign-ins).

### Resetting a forgotten password

**Profile > Password and recovery** changes your password, and sets up how you'd reset it if you
forget it. Set up at least one of these ahead of time:

- **Email me a code:** a 6-digit code goes to the email on your Profile. Needs the `STEWARD_SMTP_*`
  settings. Codes last 15 minutes and work once; at most 3 are sent per 15 minutes.
- **Security questions:** pick three (from a list, or write your own). Answers are stored as scrypt
  hashes and match without caring about capitals, spaces or punctuation.
- **Authenticator app or a recovery code:** with the authenticator app turned on under two-step sign-in.

Then **Forgot your password?** on the sign-in page (or **Forgot your current password?** on the
Profile page) asks for one of them and lets you pick a new password. A reset signs that account out
everywhere and sends a "your password was changed" email when it can. It doesn't turn off two-step
sign-in, so a guessed answer alone still isn't enough to get in. Five wrong tries in 15 minutes
pauses resets for that account and device.

Without personal sign-ins, the shared password works the same way: a password changed or reset in
Steward replaces `STEWARD_PASSWORD` (and signs everyone out). To go back to `STEWARD_PASSWORD`, run
`python -m app.users reset-shared` on the server.

## Encrypted backups

**Settings > Backups > Download encrypted backup** gives you one file holding the whole
database, the encryption key and your receipts, locked with a passphrase you choose
(AES-256-GCM with a scrypt key). Without the passphrase nobody can open it, including you,
so keep the passphrase in a password manager.

For a backup every night, set `STEWARD_BACKUP_PASSPHRASE` in `.env`. Steward writes one
to `data/backups/` (or `STEWARD_BACKUP_DIR`, e.g. a share on another disk) after the daily
sync and keeps the last 14 (`STEWARD_BACKUP_KEEP`). To check or restore one:

```bash
python -m app.backup verify steward-2026-11-24.stwbak     # asks for the passphrase
python -m app.backup restore steward-2026-11-24.stwbak    # stop Steward first
```

Restore moves the current `data/` aside to `data/pre-restore-<time>/` rather than deleting it.

## On your phone

<img src="docs/screenshots/phone.png" width="260" align="right" alt="Steward's Dashboard on a phone">

Steward is an installable web app. Open it in Safari (iPhone: Share > **Add to Home
Screen**) or Chrome (Android: menu > **Install app**) and it opens full screen with its
own icon, and the app files load instantly. Your financial data is never stored on the
phone: it always comes fresh from your server, and offline you get a message, not old numbers.

Installing needs the page to come over **HTTPS**. The easiest way is
[Tailscale](https://tailscale.com) on the server and the phone, with `tailscale serve
--https=443 http://127.0.0.1:8090` (Unraid has a Tailscale plugin), which also keeps
Steward off the public internet. A reverse proxy with a certificate (Nginx Proxy
Manager, Caddy) works too. Over plain `http://<ip>` the page still works on a phone, it just won't install.

## Connecting other apps (read-only API)

Other programs on this computer, such as a stock evaluation app, can read your positions.
Get the token from **Investments → Share positions with your other apps** and send it as
a bearer token. The API is read-only and separate from the UI password; **Regenerate**
cuts off every app using the old token.

```bash
curl -H "Authorization: Bearer stw_..." "http://127.0.0.1:8000/api/v1/positions?group=ticker"
```

| Endpoint | Returns |
|---|---|
| `GET /api/v1/positions?group=account` | One row per security per account |
| `GET /api/v1/positions?group=ticker` | One row per security, summed across accounts |
| `GET /api/v1/positions.csv` | The same as CSV |
| `GET /api/v1/accounts` | Every account and its balance |

Each position has `ticker, name, type, quantity, price, value, cost_basis, gain,
gain_pct, weight, account, price_as_of`. `weight` is the % of your total holdings.

```python
import requests
r = requests.get("http://127.0.0.1:8000/api/v1/positions",
                 params={"group": "ticker"},
                 headers={"Authorization": "Bearer stw_..."}, timeout=10)
for p in r.json()["positions"]:
    print(p["ticker"], p["quantity"], p["value"])
```

**From another container on the same server**, put both on one Docker network (see the
commented block in `docker-compose.yml`) and call `http://steward:8000/api/v1/...` from that
app's backend with the token in its own config. That keeps the token off the browser.

A browser app on another port (say a Vite dev server on 5173) also needs
`STEWARD_CORS_ORIGINS=http://localhost:5173` in `.env`.

## How it works

| Piece | What it does |
|---|---|
| `app/plaid.py` | Plaid REST calls: Link tokens, accounts, `/transactions/sync` |
| `app/sync.py` | Pulls accounts and transactions, writes a daily balance snapshot, backfills past balances when an account is first linked |
| `app/duplicates.py` | Blocks linking an account that's already linked, and merges duplicates made earlier |
| `app/categorize.py` | Assigns a category to every transaction |
| `app/budgets.py` | Monthly budgets and how much of each is spent |
| `app/investments.py` | Holdings from Plaid or entered by hand, daily prices, investment reports |
| `app/assets.py` | House, car and other hand-entered assets; RentCast home estimates |
| `app/reports.py` | The math behind each chart |
| `app/forecast.py` | The 30-90 day cash flow forecast |
| `app/business.py` | Businesses, tagging, Schedule C lines and the P&L |
| `app/taxes.py` | Quarterly estimated tax and the year-end package |
| `app/debts.py` | Debt terms, debt over time and the avalanche / snowball simulation |
| `app/trends.py` | Recurring money in and out, upcoming dates and the spending trend |
| `app/mileage.py` | Trips, per diem and the IRS mileage deduction |
| `app/independence.py` | The go-independent planner: what the business must earn, runway |
| `app/documents.py` | The document vault, expiry alerts and the tax forms checklist |
| `app/imports.py` | OFX/QFX, CSV and PDF statement import with duplicate detection |
| `app/digest.py` | The monthly email digest |
| `app/assistant.py` | Ask Steward: Claude with read-only tools over your data |
| `app/credit.py` | Credit scores and report items, CSV import, the provider hook |
| `app/splits.py` | Split transactions (the `tx_lines` view reports read from) |
| `app/users.py` | People, roles, sessions and two-step sign-in |
| `app/recovery.py` | Resetting a forgotten password: email code, security questions, authenticator |
| `app/backup.py` | Encrypted backups, nightly and from the command line |
| `app/main.py` | The JSON API, the static dashboard, and the once-a-day background sync |
| `static/` | The dashboard (vanilla JS + a vendored Chart.js, no build step) |

**Categorization order**, first match wins:

1. A category you set by hand on that transaction — never overwritten by a sync.
2. Your rules ("anything containing *kroger* is Groceries", "Starbucks under $6 out of
   the Visa is Business for my LLC"), by priority and then the most specific. Change a category on a
   transaction and say "also make a rule", or add them under **Settings > Rules**.
3. Built-in merchant keywords (about 25 patterns covering common merchants).
4. Plaid's own `personal_finance_category`.
5. Money in → Income, money out → Other.

Transfers between your own accounts, credit card payments, and investment
contributions are tagged but left out of income and spending, so moving $800 to
savings does not read as $800 of income *and* $800 of spending.

**Balance history.** Plaid gives you today's balance, not last March's. Each sync
writes one snapshot row per account per day, and when an account is first linked its
past balances are reconstructed by walking the transaction history backwards from
today's balance, so the net worth chart has history on day one. Investment accounts
are held flat before the link date, since market moves are not in the transaction feed.
Real snapshots are never overwritten by that backfill.

**The daily sync** runs inside the server at `STEWARD_SYNC_HOUR` (6am by default), so
leave the app running, or just press **Sync now** when you open it — opening the app
always records today's snapshot.

## Your data

- `data/steward.db` — everything, `chmod 600`.
- `data/documents/` and `data/receipts/` — the files you upload.
- `data/secret.key` — the key that encrypts the Plaid access tokens. Back both up
  together; one is useless without the other. An encrypted backup (Settings > Backups)
  holds both.
- `.env` and `data/` are gitignored. Keep it that way.
- **Export CSV** on the Transactions tab gives you everything in a plain file.
- Unlinking a bank deletes its accounts, transactions and history here, and tells
  Plaid to drop the connection.

## Disclaimer

Steward is free software provided **as is, without warranty of any kind**. It is not financial,
investment, tax or legal advice. Budgets, forecasts, tax estimates, debt plans and Ask Steward's
answers are estimates that can be wrong or out of date; check anything important with your bank
and a qualified professional before you act on it.

To the fullest extent the law allows, the authors, contributors and FlexTek LLC are not liable for any
loss or damage from using Steward, including lost money, missed payments, fees, tax penalties,
investment losses, lost data, a breach of your installation, or problems with Plaid, your bank or
any other service. You are responsible for securing the computer or server you run it on.

When Steward opens it asks you to agree to this notice. Tick **Do not show this again** to stop
seeing it; that choice is saved on the server for your sign-in (or for the whole install without
personal sign-ins), so it follows you to other browsers and devices. The notice stays under
**Settings > About and disclaimer**, where **Show it again when I open Steward** undoes the choice. The full text is in [DISCLAIMER.md](DISCLAIMER.md), and the
[license](LICENSE) has its own no-liability terms.

## Contributing

Issues and pull requests are welcome. By submitting a contribution you agree that FlexTek LLC
may use, change and license it under any terms, so the project can stay under one owner. Please keep changes self-hosted and privacy-first: no
telemetry, no third-party calls that aren't opt-in, and every new optional feature gets a switch
under Settings > Features. Never include real financial data in issues, screenshots or test fixtures;
use **Load demo data** instead.

Report security problems privately as described in [SECURITY.md](SECURITY.md), not in a public issue.

## Support Steward

Steward is free, with no paid tier, no ads and no tracking, and that won't change. If you'd
like to say thanks or help cover development time, you can
[buy me a coffee on Ko-fi](https://ko-fi.com/soundmanj2005). Every feature works the same whether you donate or not.

<a href="https://ko-fi.com/soundmanj2005"><img src="https://img.shields.io/badge/Support%20Steward-Ko--fi-FF5E5B?logo=ko-fi&logoColor=white" alt="Support Steward on Ko-fi"></a>

## License

Steward is **source-available, not open source**. You can read, run, copy and change the code
for noncommercial purposes (your own household, hobby projects, study, charities, schools and
other noncommercial organizations) under the
[PolyForm Noncommercial License 1.0.0](LICENSE).

**You can track your business in Steward; you can't make money from Steward.** Using the
Business tab to track your own business or self-employment income, expenses, mileage and taxes is
allowed. What's not allowed is selling Steward or a modified copy, offering it as a hosted or paid
service, running it for other people's finances as a business, or bundling it into a product you
sell. FlexTek LLC does not offer commercial licenses at this time. The [LICENSE](LICENSE) notice
spells this out on top of the PolyForm terms.

Copyright (c) 2026 FlexTek LLC.

Everyone can get a free license key for noncommercial use (see
[Getting a license key](#getting-a-license-key)). Keys go
under **Settings > License**. Steward
checks the key with the FlexTek license server (`https://licensing.soundmanj.xyz`), then keeps working
offline and renews about once a day. Removing the license there frees its slot for another server.
Installs without a key never contact the license server.
