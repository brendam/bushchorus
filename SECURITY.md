# Security policy

## Scope

The clip-review web app in `bushchorus/webapp/` is the one part of bushchorus that listens on a
network. It is built for a trusted network such as a home network, where everyone who can reach
its port may browse every detection, play every clip and record or change verdicts under any
registered reviewer's name. The app is not safe to use on an internet-connected server because
it doesn't have the protections a public app needs, such as authentication, cross-site request
forgery (CSRF) protection and rate limiting. Reports of those missing controls are out of
scope. The sections below say which versions are supported, how to put authentication in front
of the app, what the port still exposes, what the app writes and reads, and how to report a
vulnerability. The detection pipeline scripts are local only. They run on your computer and
read your own files.

## Supported versions

Security fixes go to the latest commit on `main`. Older commits are not patched.

## Reaching the app from outside your network

The one supported way is a `cloudflared` tunnel with a Cloudflare Access application in front
of it. A port forwarded to the internet gives everyone every clip and verdict. The tunnel and
the Access application are set up as
[the review app NAS guide's section on reviewers outside the network](docs/review-app-synology-nas-deploy.md#reviewers-outside-the-network) describes, and the app's
own settings for them are in [the review app installation guide's Cloudflare Access section](docs/review-app-install.md#cloudflare-access).

With both `BUSHCHORUS_ACCESS_TEAM` and `BUSHCHORUS_ACCESS_AUD` set, the app checks the
`Cf-Access-Jwt-Assertion` header on every request that carries one, in
`bushchorus/webapp/identity.py`: the signature is checked as RS256 against the team's published
keys at `https://<team>.cloudflareaccess.com/cdn-cgi/access/certs`, `<team>` being
`BUSHCHORUS_ACCESS_TEAM`, the audience must be the application's AUD tag, the issuer must be
the team domain, and `exp` and `iat` must be present. A token that fails any check is refused
with 401, and every token is refused with 503 while those keys cannot be fetched. The verified
email is then matched to a registered reviewer, and an email that matches none is refused with 403.
Reviewers are registered through the settings in
[the review app installation guide's Reviewer identity section](docs/review-app-install.md#reviewer-identity) and the Cloudflare Access section
after it. Removing a reviewer from those settings does not revoke their login, because the app
keeps each registered email it has seen; remove the person from the Access policy. How the app
decides whose name a verdict is saved under is in
[the review app maintainers' guide's Reviewer identity section](docs/review-app-maintainers.md#reviewer-identity).

With either variable unset the app checks no header and trusts the network. Its startup log
says which mode it is in: `Access verification on` or `Access verification off`.

With Access configured, it is the only authentication. Removing the Access application from the
tunnel lets every visitor in. The app ignores the plain `Cf-Access-Authenticated-User-Email`
header, since any client on the network can set a header and only a signed token is checked.

The public demonstration at `demo.bushchorus.au` is not the app. It is a static copy of saved
pages and clips, served by Cloudflare with no app process, store or write path behind it, so
it needs no authentication.

## The port

A request with no `Cf-Access-Jwt-Assertion` header is not refused. It is treated as the app's
own reviewer, the one named in `BUSHCHORUS_REVIEWER_ID`, whether or not Access is configured,
and a write from it is saved under any registered reviewer its body names. Access adds the
header to every request that comes through the tunnel, so a request without one reached the
port directly. Configuring Access does not protect the port itself: while the port
is published, every client on that network bypasses Access.

The supplied compose files, `bushchorus/webapp/docker-compose.yml` and
`bushchorus/webapp/deploy/compose.yml`, publish the port on every interface of the host so that
the app can be used on your own network. Keep that port behind your router or firewall. If the
app is to be reached only through the tunnel, delete the `ports:` lines from
`deploy/compose.yml`: its `cloudflared` service reaches the app on the stack's own network and
needs no published port.

## Data and file access

The app writes only `reviews.sqlite` and its clip cache, under `BUSHCHORUS_REVIEW_DIR`, and
the snapshots of that database it makes under `BUSHCHORUS_BACKUP_DIR`. The detection stores,
the report tables, the photos, the reference calls and the recordings are opened only for
reading, and the supplied compose files mount their folders read-only.

A clip request names a recording. A name with a path separator or `..` is refused, and the
file is looked for only under the audio folders. `ffmpeg` is started with an argument list,
so no shell parses the name.

## Reporting a vulnerability

Please report privately through the repository's security advisories, as GitHub's
[guide to reporting a vulnerability privately](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately) describes. There is no security contact email.
Include the version shown at the foot of the home page (also returned by `/healthz`), the steps
to reproduce and what the problem lets a visitor do. If private reporting is not available,
open an issue whose title says it is a security report and leave the details out; the
maintainer will reply there with a private way to send them. Please keep exploit detail private
until a fix is published.
