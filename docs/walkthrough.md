# Walkthrough script (about 4 minutes)

A shot list for recording the demo video. Before recording, have project 1
running (`make up` there), run `make up` here, and let one deploy finish so
there is a green run to show.

Prepare two branches in advance so nothing has to be typed on camera:

- `demo/bad-dependency`: pin a dependency in `app/requirements.txt` to an old
  version with a known HIGH vulnerability, and open a pull request.
- `demo/bad-release`: change `/readyz` in `app/app.py` to always return 503,
  ready to merge to `main`.

| Time | On screen | Say |
|---|---|---|
| 0:00 | README, pipeline diagram | "This pipeline takes a container from commit to production on AWS. It stores no AWS keys, it stops at the first failed security gate, and it rolls a bad release back by itself." |
| 0:25 | Repository settings, Secrets and variables | "There are no AWS secrets here, only variables: role names and a region. Each job proves its identity to AWS with a short-lived token." |
| 0:45 | README, OIDC diagram | "Two roles. The build role trusts the main branch and can only push an image. The deploy role trusts the production environment and can only roll one service." |
| 1:10 | Terminal: `make verify` | "Every gate also runs locally with the same scanner version, so a failure in CI can be reproduced with one command." |
| 1:35 | The `demo/bad-dependency` pull request, failed check | "Here is a pull request that adds a vulnerable dependency. The source scan fails, and the pipeline never builds an image or asks for credentials." |
| 2:00 | A green run on `main`, job graph | "On main the same gates run, then the image that was scanned is pushed by digest and deployed." Open the deploy job summary. |
| 2:25 | Merge `demo/bad-release`, open the run | "Now a release that passes its tests but breaks in production: readiness always fails." |
| 2:50 | Deploy job log, then the run summary | "The tasks start, the smoke test fails through the load balancer, and the script redeploys the previous task definition. The summary says what happened." |
| 3:20 | Terminal: `curl $APP_URL/` | "The service is still answering with the previous version. Users never saw the bad release." |
| 3:40 | README, decisions section | "The decisions section covers why OIDC, why two roles, why the gate ignores unfixable findings, and what is deliberately left out. The repository and a lab version are linked below." |

Afterwards, revert the bad release on `main` and close the demo pull request.

## Post to go with it

> I built a CI/CD pipeline for AWS that has no access keys to leak.
>
> - GitHub Actions authenticates with OIDC: one-hour credentials, two narrow roles
> - Four gates before any credential exists: tests, source scan, IAM tests, image scan
> - The image that was scanned is the image that ships, deployed by digest
> - A bad release is rolled back twice over: by ECS if tasks are unhealthy, by the
>   pipeline if the smoke test fails
> - The rollback logic is tested against a fake AWS CLI, so it is proven before
>   it is needed
>
> The image gate failed on my own first build: five HIGH findings in pip and
> setuptools. The fix was to ship an image with no package manager at all.
>
> Repo: https://github.com/mustaphahaadi/aws-cicd-security-gates
