# Sign in with Apple Setup Guide (Deferred)

> **Notice**: Sign in with Apple requires a paid Apple Developer Program membership ($99/year) and a publicly reachable domain with valid SSL (HTTPS). It **cannot** be tested or executed on `localhost`.

### Prerequisites
- Active Apple Developer Program account.
- Registered App ID with **Sign in with Apple** capability enabled.
- Registered Services ID for web authentication.
- Private Key (`.p8` file) with Key ID generated in Apple Developer portal.
- Publicly accessible HTTPS domain with SPF/DKIM verification.

### Apple Developer Portal Configuration
1. **Identifiers**: Register a **Services ID** (e.g. `com.campuspulse.auth`).
2. **Sign in with Apple**: Check the box and click **Configure**.
3. **Primary App ID**: Associate with your primary App ID.
4. **Domains & Subdomains**: Enter your verified HTTPS domain (e.g., `pulse.campus.edu`).
5. **Return URLs**: Enter `https://pulse.campus.edu/auth/apple/callback`.
6. **Keys**: Create and download a private key (`AuthKey_XXXXXXXXXX.p8`) for Sign in with Apple.

### CampusPulse Environment Variables
```env
ENABLE_APPLE_AUTH=true
APPLE_CLIENT_ID=com.campuspulse.auth
APPLE_TEAM_ID=XXXXXXXXXX
APPLE_KEY_ID=XXXXXXXXXX
APPLE_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----"
```

### Current Status
In the current development and demo environment, `ENABLE_APPLE_AUTH` defaults to `false`. The endpoint `/auth/apple/login` returns HTTP 501 with a descriptive message explaining the localhost limitation.
