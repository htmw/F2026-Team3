# Frontend development

Use a Node version supported by the test dependencies: Node 22.22.2+, Node 24.15+ within the 24.x line, or Node 26+. Node 24.21.0 is the tested default in .nvmrc. Node 24.13.0 is too old for jsdom 30.1.3.

With nvm installed, run from this directory:

```sh
nvm install
nvm use
npm ci
npm test
npm run build
npm audit
```

On Windows, use nvm-windows to install/select 24.21.0 and use npm.cmd if PowerShell blocks npm.ps1. Do not relax the execution policy to run npm.

Start the backend separately with its documented database setup, then run npm run dev. Vite proxies /api to API_PROXY_TARGET (default http://localhost:4000); configure that target for your local backend. Keep keys in the backend private configuration, never in frontend environment variables. Stop this checkout's dev server before npm ci on Windows if native CSS modules are locked; restart afterward.

Security repair details and the relationship between the Mac verification reports are recorded in ../docs/testing/FRONTEND_DEPENDENCY_REVIEW.md.
