# Gmail setup (read-only) — step by step

HireMate can read your job emails to **suggest** status updates ("Applied → Interview").
This page sets up the Google side. It takes about 15 minutes and costs nothing.

**What HireMate can and can't do with Gmail**

- It asks for exactly one permission: `https://www.googleapis.com/auth/gmail.readonly`
  ("View your email messages and settings"). The backend refuses and gives back any token
  that has a different or bigger permission.
- It never sends, deletes, labels or changes email. Read-only access can't do those things.
- Connecting Gmail is separate from logging in to HireMate. You do it in **Settings**.
- The refresh token is stored **encrypted** (Fernet) in MongoDB. "Disconnect Gmail" revokes it
  at Google and deletes it.

> Google renames console pages from time to time. If a name below doesn't match, look for the
> closest one. In 2025–2026 the OAuth pages are grouped under **Google Auth Platform**
> (Branding, Audience, Clients, Data Access). Older consoles call it **APIs & Services →
> OAuth consent screen / Credentials**.

---

## 1. Create a Google Cloud project

1. Open <https://console.cloud.google.com/> and sign in with the Google account you will use for testing.
2. Use the project picker at the top, then **New project**. Name it, for example `hiremate-dev`, and click **Create**.
3. Make sure the new project is selected in the picker.

## 2. Enable the Gmail API

1. Go to **APIs & Services → Library**.
2. Search for **Gmail API**, open it and click **Enable**.

## 3. Set up the OAuth consent screen (Testing mode)

1. Go to **Google Auth Platform → Branding**. In older consoles this is **OAuth consent screen**. Click **Get started** if asked.
2. **App name:** `HireMate (dev)`. **User support email:** your email.
3. **Audience:** choose **External**. You can't choose Internal without a Google Workspace organisation.
4. **Contact information:** your email. Accept the policy and click **Create**.
5. Go to **Audience** and leave **Publishing status: Testing**. Do not click "Publish app".
6. Under **Test users**, click **Add users**, add **your own Gmail address**, and save.
   Only test users can connect while the app is in Testing mode.
7. Go to **Data Access → Add or remove scopes**. Add `https://www.googleapis.com/auth/gmail.readonly`
   (search for "gmail.readonly") and save. It shows up under **restricted scopes**. That is expected (see the end of this page).

## 4. Create a Web OAuth client

1. Go to **Google Auth Platform → Clients**. In older consoles: **Credentials → Create credentials → OAuth client ID**.
2. **Create client**, with **Application type: Web application**. **Name:** `HireMate local`.
3. **Authorized redirect URIs**, then **Add URI**:

   ```
   http://localhost:8000/api/gmail/callback
   ```

   This must match **exactly**: same scheme, host, port and path, and no trailing slash.
   Google allows `http://` only for `localhost`. A deployed backend needs an `https://` URI
   here, plus the same value in `GOOGLE_REDIRECT_URI`.
4. You don't need **Authorized JavaScript origins**. The browser never talks to Google's token endpoint; only the backend does.
5. Click **Create**. Copy the **Client ID** and **Client secret**. Treat the secret like a password.

## 5. Put the values in `backend/.env`

```bash
# generate the encryption key for stored tokens (keep it secret; changing it later means reconnecting)
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Then add the following to `backend/.env`. That file is git-ignored, so never commit these values.

```ini
GOOGLE_CLIENT_ID=1234567890-abc.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=GOCSPX-...
GMAIL_TOKEN_KEY=<the key you just generated>
# optional, these are the defaults:
GOOGLE_REDIRECT_URI=http://localhost:8000/api/gmail/callback
FRONTEND_URL=http://localhost:3000
```

Leave **all** Gmail variables empty to switch the feature off. If only some are set, the backend
refuses to start and tells you which ones are missing, so a typo can't silently turn Gmail off.

## 6. Connect

1. Restart the backend (`uvicorn app.main:app --reload --port 8000`) and open <http://localhost:3000>.
   Use `localhost` everywhere, not `127.0.0.1`, so the login cookie is sent back on the return trip.
2. Log in to HireMate, open **Settings → Gmail** and click **Connect Gmail**.
3. Google shows **"Google hasn't verified this app"**. That is normal in Testing mode.
   Click **Continue**, tick **View your email messages and settings**, and continue.
4. You land back on Settings with "Gmail connected" and your Gmail address.

**If it fails**

| What you see | Fix |
|---|---|
| `Error 400: redirect_uri_mismatch` | The URI in step 4 and `GOOGLE_REDIRECT_URI` must be identical. |
| `Error 403: access_denied` / "app is being tested" | Add your address under **Audience → Test users**. |
| "That connect link expired" | The attempt took longer than 10 minutes, or the page was reloaded. Click Connect again. |
| "needs the View your email messages permission" | You unticked the Gmail box on Google's screen. Connect again and tick it. |
| Sent to the login page | You weren't logged in to HireMate in this browser, or you mixed `localhost` and `127.0.0.1`. |

## 7. Disconnect

**Settings → Gmail → Disconnect** revokes the token at Google and deletes it from MongoDB.
"Delete my account" does the same. You can also check or remove access yourself at
<https://myaccount.google.com/permissions>.

---

## Testing mode vs. a public launch (Google's rules, checked December 2026)

Testing mode is enough for a portfolio project. Know its limits:

- **Up to 100 test users**, and only people you added can connect.
- **Access expires after 7 days.** In Testing mode Google expires a test user's authorization,
  including the refresh token, seven days after consent. Once that happens, HireMate's Gmail
  check fails and you simply click **Reconnect** in Settings.
- Users see the "unverified app" warning.

`gmail.readonly` is a **restricted** scope. To let the public use it, you would need to:

1. Publish the app (Publishing status **In production**) and pass **Google's OAuth app verification**:
   brand verification, a privacy policy on a domain you own, and a demo video of how the data is used.
2. Meet Google's **API Services User Data Policy**, including the *Limited Use* requirements for restricted scopes.
3. Pass an **independent security assessment** (CASA, through the App Defense Alliance) from a
   Google-approved assessor. You must **renew it every 12 months**. Google estimates verification
   with an assessment takes several weeks, and the assessment usually costs money.

Google changes these rules, so re-check them before any launch:

- [Restricted scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)
- [Gmail API scopes](https://developers.google.com/workspace/gmail/api/auth/scopes)
- [OAuth verification FAQ](https://support.google.com/cloud/answer/9110914)
- [Manage app audience (Testing limits)](https://support.google.com/cloud/answer/15549945)
