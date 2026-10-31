# Deploying BUCreditTransfer (CI/CD)

**Pipeline:** `azure-pipelines.yml` (Azure DevOps, branch `master`). **Infrastructure:** `infra/main.bicep` (one Linux App Service). **Database:** the existing Azure SQL database `credittransferv1` (not created or changed by the pipeline; the app creates its own tables and settings when it starts).

**The URL** (after the first successful run):

```
https://bucredittransfer-hackathon.azurewebsites.net/BUCreditTransfer
https://bucredittransfer-hackathon.azurewebsites.net/health        (machine-readable)
```

`bucredittransfer-hackathon` is the `webAppName` variable in the pipeline; it must be unique across Azure. If the name is taken, change it there and the URL changes with it (keep "bucredittransfer" in it).

**Sign-in.** Nothing but the home page and `/health` is public. Students and staff sign in with a one-time code emailed to them (no passwords): a student gives their BU ID or email and the code goes to the address in `dbo.students`; staff give their email, which must be listed in the `admin.emails` setting in `rule_settings` (comma separated; the `staff.posting_email` addresses also work). A code works once, for `web.login_code_minutes` minutes (10), with five tries; a sign-in lasts `web.session_hours` (8). Students see only their own cases. `--auth-test` runs the whole thing end to end against the database with a stand-in mailbox.

The staff view is the dashboard: where every case and course stands (cases by status, courses by status, open cases past their deadline, courses waiting for a decision, share of courses decided). Click a tile or a bar to see those cases or courses. It shows counts, case ids, course codes and statuses only, never a student's name, id or email, an evaluator or the content of any mail. `/health` is the machine-readable check the pipeline's smoke test uses.

## One-time setup (about 15 minutes, in Azure DevOps and the Azure portal)

1. **Service connection.** Project settings > Service connections > New > *Azure Resource Manager* > *Workload identity federation (automatic)* > pick the subscription that holds the resource group `rg-beyond-the-build`. Name it exactly `BUCreditTransfer-Azure`. Tick *Grant access to all pipelines* (or approve it on the first run). The identity needs **Contributor** on that resource group.
2. **Secrets.** Pipelines > Library > *Variable group* named `BUCreditTransfer-secrets` with four variables, each marked secret (the padlock):

   | Variable | Value |
   |---|---|
   | `SqlConnectionString` | the Azure SQL connection string for `credittransferv1` (server `creditbridge`) |
   | `MailAppPassword` | the Gmail App Password of the intake mailbox (use the rotated one) |
   | `OpenAiApiKey` | the Azure OpenAI API key (use the rotated one) |
   | `DecisionHmacKey` | 32 or more random characters. **Changing it later makes every evaluator packet already sent stop verifying.** |

   These are the same values that are in your local `dotnet user-secrets` (`Sql:ConnectionString`, `Mail:AppPassword`, `AzureOpenAI:ApiKey`, `Decision:HmacKey`).
3. **SQL firewall.** Azure portal > SQL server `creditbridge` > Networking > turn on *Allow Azure services and resources to access this server* (or add the web app's outbound IPs). Without this the page reports `degraded` and the pipeline's smoke test fails.
4. **Create the pipeline.** Pipelines > New pipeline > *Azure Repos Git* > this repository > *Existing Azure Pipelines YAML file* > branch `master`, path `/azure-pipelines.yml` > Save. On the first run approve the permission requests (service connection, variable group, environment `BUCreditTransfer-prod`, which is created automatically).
5. **Push the three new files to `master`** (`azure-pipelines.yml`, `infra/main.bicep`, `DEPLOY.md`) together with the small web changes in `src/TransferAgent.Worker` (`StatusWeb.cs`, `MailLoop.cs`, `Program.cs`, the project file). Every later push to `master` builds, tests and deploys. A pull request only builds and tests.

## What the pipeline does

1. **Build:** .NET 8 restore, build, the 619 unit tests (no database or model needed), publish, zip.
2. **Deploy** (master only): create or update the App Service from `main.bicep`, set the four secrets as app settings, deploy the zip, then call `/BUCreditTransfer/health` until it answers 200 (up to 4 minutes) and print `DEPLOYED: <url>`.

## The live mail loop is OFF in the cloud copy until you turn it on

The cloud copy starts with `Worker__RunMailLoop=false`: it serves the status page and nothing else. Two workers reading the same Gmail mailbox would race each other, so:

1. Stop the worker on your machine.
2. Run the pipeline manually and set the parameter **Run the live mail loop in the cloud copy** to true.
3. From then on the cloud copy is the one worker. To go back to running locally, set the parameter to false again first.

## Things the pipeline deliberately does not do

- It does not run the integration or live-model test suites (`--intake-test`, `--demo`, ...): they need the real database and model and are run on a developer machine.
- It does not create the database, the Gmail mailbox, the Azure OpenAI deployment or the roster data.
- The evaluators' email addresses, the staff address (`rule_settings staff.posting_email`) and the student roster are data in Azure SQL, not part of the deployment (see the manual to-do list).

## Rolling back

Re-run an earlier successful build's *Deploy* stage from the Pipelines page (Runs > pick the run > Rerun stage), or revert the commit on `master`.
