# Privacy

*FlexTek LLC · Effective [[DATE YOU PUBLISH THIS]] · Questions: [[CONTACT EMAIL]]*

This covers the Steward software and the Steward Android app. The FlexTek licensing site, where
you get a free license key, has its own policy at https://licensing.soundmanj.xyz/privacy.

## The short version

- Steward runs on your own computer or server. **FlexTek never receives your financial data**:
  not your bank connections, transactions, balances, taxes, documents, receipts or questions to
  Ask Steward. There is no hosted version.
- Steward has no telemetry, analytics, ads or tracking.
- Steward only connects to outside services that you set up or turn on (listed below).
- The person who runs a Steward install controls, and is responsible for, all the data in it.

## Where your data lives

Everything is in `data/` on the machine that runs Steward: the SQLite database, uploaded
documents and receipts, and the key that encrypts bank tokens, two-step sign-in secrets and the
optional Anthropic key. Back it up and keep it private. Deleting `data/` deletes everything;
unlinking a bank deletes its data and tells Plaid to drop the connection.

## Outside services

| Service | When Steward uses it | What it gets | Their policy |
|---|---|---|---|
| Plaid | You link a bank with your own Plaid keys | Your bank connection; returns accounts and transactions | https://plaid.com/legal/#end-user-privacy-policy |
| Anthropic | You add an API key for Ask Steward | Your question and the figures needed to answer it | https://www.anthropic.com/legal/privacy |
| Yahoo Finance | You refresh prices of investments you added by hand | Ticker symbols only | https://legal.yahoo.com/us/en/yahoo/privacy/index.html |
| RentCast | You add a RentCast key and refresh a home's value | That home's address | RentCast's privacy policy at rentcast.io |
| ntfy | You turn on push alerts | The alert text | https://docs.ntfy.sh/privacy/ |
| Your email server | You turn on email alerts or the monthly digest | The alert or digest text | Your email provider's |
| FlexTek licensing server | You activate a license key | The key, a random ID for this install, a label like "steward (Linux)", and a daily check-in | https://licensing.soundmanj.xyz/privacy |

Plaid, Anthropic and RentCast use **your own** accounts and keys, so you agree to their terms
directly. FlexTek isn't a party to them and sees none of that traffic.

## Cookies

Steward sets one sign-in cookie (`HttpOnly`, `SameSite=Strict`) on your own server. It's needed
to keep you signed in; there are no analytics or advertising cookies, so there's no cookie banner.

## Other people in your household

If you add household members or store anyone else's financial information, you're responsible for
having their permission and protecting it. Each person can have their own sign-in and role.

## The Android app

The Steward app connects your phone to your own Steward server and shows that server's pages. It
saves the server addresses you enter on your phone only. It sends nothing to FlexTek, has no
analytics or ads, and asks only for network access. Uninstalling it removes the saved addresses.

## Donations and GitHub

Ko-fi and Stripe handle donations; FlexTek receives what Ko-fi shares (usually your name or display
name, amount, message and email) and uses it only to say thanks. Issues and pull requests on GitHub
are public, so never post real financial data there.

## Changes

Changes to this notice will be made in this file, with the date above updated. The history is in
the repository.
