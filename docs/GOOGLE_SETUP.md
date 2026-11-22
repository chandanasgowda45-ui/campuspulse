# Google Cloud Console Setup Guide for CampusPulse

Follow these exact steps to obtain credentials for Google Sign-In:

### Step 1: Create or select a Google Cloud Project
1. Navigate to the [Google Cloud Console](https://console.cloud.google.com/).
2. Click the project dropdown at the top and select **New Project**.
3. Name your project (e.g., `CampusPulse-Dev`) and click **Create**.

### Step 2: Configure the OAuth Consent Screen
1. In the left navigation menu, go to **APIs & Services** > **OAuth consent screen**.
2. Select User Type **External** (or **Internal** if within a Google Workspace organization) and click **Create**.
3. Fill in the required fields:
   - **App name**: `CampusPulse`
   - **User support email**: Your email address
   - **Developer contact information**: Your email address
4. Click **Save and Continue**.
5. In the **Scopes** step, click **Add or Remove Scopes** and select:
   - `.../auth/userinfo.email`
   - `.../auth/userinfo.profile`
   - `openid`
6. Click **Save and Continue**, then finish the wizard.

### Step 3: Create OAuth 2.0 Credentials
1. Go to **APIs & Services** > **Credentials**.
2. Click **+ Create Credentials** at the top and choose **OAuth client ID**.
3. In **Application type**, select **Web application**.
4. Set **Name** to `CampusPulse Web Client`.
5. Under **Authorized JavaScript origins**, add:
   - `http://localhost:5000`
   - `http://127.0.0.1:5000`
6. Under **Authorized redirect URIs**, add:
   - `http://localhost:5000/auth/google/callback`
   - `http://127.0.0.1:5000/auth/google/callback`
7. Click **Create**.
8. Copy the generated **Client ID** and **Client Secret**.

### Step 4: Configure CampusPulse `.env`
Open `D:\CampusPulse\.env` and add:
```env
GOOGLE_CLIENT_ID=<Your_Google_Client_ID>
GOOGLE_CLIENT_SECRET=<Your_Google_Client_Secret>
BASE_URL=http://localhost:5000
```
Restart the application server. The "Continue with Google" button will become visible and operational on the login page.
