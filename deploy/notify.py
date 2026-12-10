"""Send authenticated requests from the successful Actions deploy job (stdlib only)."""
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request


def signature(body, secret):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def main():
    url = os.environ["DEPLOY_WEBHOOK_URL"]
    secret = os.environ["DEPLOY_WEBHOOK_SECRET"]
    if not url.startswith("https://") or len(secret) < 64:
        raise SystemExit("HTTPS URL and a secret of at least 64 characters required")
    payload = {
        "repository": os.environ["GITHUB_REPOSITORY"],
        "ref": os.environ["GITHUB_REF"],
        "sha": os.environ["GITHUB_SHA"],
        "run_id": os.environ["GITHUB_RUN_ID"],
        "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"],
    }
    # Never follow a redirect carrying a signed deployment request to another host.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(NoRedirect())
    deadline = time.monotonic() + 1500
    while time.monotonic() < deadline:
        body = json.dumps({**payload, "timestamp": int(time.time())}).encode()
        request = urllib.request.Request(url, data=body, headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": signature(body, secret),
        })
        try:
            with opener.open(request, timeout=30) as response:
                result = json.load(response)
        except urllib.error.HTTPError as error:
            raise SystemExit(f"Webhook rejected request: HTTP {error.code}") from None
        except (urllib.error.URLError, TimeoutError):
            # Same SHA is idempotent even if the response was lost.
            print("Temporary HTTPS failure; retrying", flush=True)
            time.sleep(15)
            continue
        status = result.get("status")
        print(f"Deployment {payload['sha']}: {status}", flush=True)
        if status == "success":
            return
        if status not in ("queued", "running"):
            raise SystemExit("Deployment stopped; inspect private hosting logs")
        time.sleep(15)
    raise SystemExit("Timed out waiting for cron worker; inspect hosting status before retrying")


if __name__ == "__main__":
    main()
