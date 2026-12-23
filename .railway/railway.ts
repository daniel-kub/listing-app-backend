// Infrastruktura na Railway: API + MySQL + wolumen na zdjęcia. Instrukcja: README.md, „Wdrożenie na Railway”.
// Push na main wdraża kod, ale zmiany w TYM pliku wchodzą dopiero po `railway config apply`.
// Plik opisuje całe środowisko: usunięcie stąd zasobu usuwa go też z Railway.
import { defineRailway, github, mysql, preserve, project, service, volume } from "railway/iac";

const REGION = "europe-west4-drams3a"; // Amsterdam

export default defineRailway(() => {
  const db = mysql("MySQL", { region: REGION });
  const uploads = volume("uploads", { region: REGION });

  const api = service("listing-app-backend", {
    source: github("daniel-kub/listing-app-backend", { branch: "main" }),
    build: { builder: "RAILPACK" },
    // Pusta baza dostaje schema.sql; niepełna (brak migracji) zatrzymuje wdrożenie.
    preDeploy: "python init_db.py",
    start: "fastapi run main.py", // port bierze ze zmiennej PORT
    healthcheck: "/openapi.json",
    healthcheckTimeout: 120,
    deploy: { restartPolicyType: "ON_FAILURE", restartPolicyMaxRetries: 5 },
    // Tylko 1 instancja: limiter i połączenia czatu są w pamięci procesu, a wolumen wyklucza repliki.
    replicas: { [REGION]: 1 },
    volumeMounts: { "/data": uploads },
    env: {
      RAILPACK_PYTHON_VERSION: "3.14",
      // Sieć wewnętrzna proxy Railway: bez tego limity logowania widzą IP proxy zamiast użytkownika.
      // Nie ustawiać "*", bo wtedy klient może podać dowolne IP w X-Forwarded-For.
      FORWARDED_ALLOW_IPS: "100.64.0.0/10",

      DB_HOST: db.env.MYSQLHOST,
      DB_USER: db.env.MYSQLUSER,
      DB_PASSWORD: db.env.MYSQLPASSWORD,
      DB_DB: db.env.MYSQLDATABASE,

      UPLOAD_DIR: "/data",
      AI_VERIFICATION_MODE: "false",
      OAUTH_PROVIDER: "gorkaapi",
      GORKA_REDIRECT_URI: "https://${{RAILWAY_PUBLIC_DOMAIN}}/api/auth/gorkaapi/callback",
      GORKA_APP_REDIRECTS: "listingapp://auth",

      // Losowane raz przez Railway.
      JWT_SECRET: { generator: "${{secret(64)}}", isSealed: true },
      OTP_SECRET: { generator: "${{secret(64)}}", isSealed: true },

      // Wartości ustawiane ręcznie w Railway, nigdy w repo.
      RESEND_API_KEY: preserve(), // SMTP jest na Railway blokowane poza planem Pro
      EMAIL_FROM: preserve(), // adres w domenie zweryfikowanej w Resend
      EMAIL_WITH_AUTO_VERIFY: preserve(),
      GOOGLE_CLIENT_IDS: preserve(),
      GORKA_CLIENT_ID: preserve(),
      GORKA_CLIENT_SECRET: preserve(),
      ANTHROPIC_API_KEY: preserve(), // wymagany tylko przy AI_VERIFICATION_MODE=true
      FCM_SERVICE_ACCOUNT: preserve(), // opcjonalne: powiadomienia push
    },
  });

  return project("listing-app", { resources: [db, uploads, api] });
});
