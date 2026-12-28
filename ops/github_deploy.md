# Releasing from GitHub Actions

The `deploy` job in [`ci.yml`](../.github/workflows/ci.yml) updates an existing Lambda function.
Set up once:

1. In IAM, add the OpenID Connect provider `https://token.actions.githubusercontent.com` with the
   audience `sts.amazonaws.com`.
2. Create a role with the two policies below. Replace `ACCOUNT_ID` and `BUCKET`.
3. Publish a version of the function, create the alias `live` on it, let API Gateway invoke the
   alias, and point the API's integration at the alias.
4. Add the repository secrets `AWS_DEPLOY_ROLE_ARN` and `DEPLOY_BUCKET`.

## Who may use the role

Only a workflow running on this repository's `main` branch. The numbers in `sub` are GitHub's IDs
for the owner and the repository. A fork needs its own value, which
`gh api repos/OWNER/REPO/actions/oidc/customization/sub` shows as `sub_claim_prefix`.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::ACCOUNT_ID:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": "repo:Ritik7nehra@120502199/decisionvault@1338658780:ref:refs/heads/main"
        }
      }
    }
  ]
}
```

## What the role may do

Upload release zips and release this one function. It cannot create resources, change
permissions or read the database connection string directly. Because it can change the
function's code, whoever can push to `main` controls what the function does.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ReleaseZips",
      "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:GetObject"],
      "Resource": "arn:aws:s3:::BUCKET/ci/*"
    },
    {
      "Sid": "ReleaseTheFunction",
      "Effect": "Allow",
      "Action": [
        "lambda:UpdateFunctionCode",
        "lambda:PublishVersion",
        "lambda:GetFunctionConfiguration",
        "lambda:GetAlias",
        "lambda:UpdateAlias",
        "lambda:InvokeFunction"
      ],
      "Resource": [
        "arn:aws:lambda:us-east-2:ACCOUNT_ID:function:decisionvault",
        "arn:aws:lambda:us-east-2:ACCOUNT_ID:function:decisionvault:*"
      ]
    }
  ]
}
```

## Going back by hand

Point the `live` alias at an earlier version number. Migrations only add columns, tables and
indexes, so an earlier version keeps working.
