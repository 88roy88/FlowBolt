import json

from fastapi import APIRouter, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse

from flow44.config import settings

router = APIRouter()

QUICK_SIGN_IN_BUTTON_SCRIPT = """
<script>
  const signIn = () => {
    const popup = window.open(%s, "sso_auth", "width=520,height=720");
    if (!popup) return alert("Popup blocked");
    const request = () => popup.postMessage({type: "requestCredentials", doesTokenHaveExpirationDate: true}, "*");
    const timer = setInterval(() => (popup.closed ? stop() : request()), 500);
    const stop = () => { clearInterval(timer); window.removeEventListener("message", onMessage); };
    const onMessage = (event) => {
      const data = event.data || {};
      if (event.source !== popup || String(data.message ?? data.type).toLowerCase() !== "delivercredentials") return;
      ui.preauthorizeApiKey("APIKeyHeader", data.auth_token);
      stop();
      popup.close();
    };
    window.addEventListener("message", onMessage);
  };

  const addSignInButton = () => {
    const wrapper = document.querySelector(".auth-wrapper");
    if (!wrapper || wrapper.querySelector("#sso-sign-in")) return;
    const button = document.createElement("button");
    Object.assign(button, {id: "sso-sign-in", className: "btn", textContent: "Quick Sign In"});
    button.style.marginRight = "12px";
    button.onclick = signIn;
    wrapper.prepend(button);
  };
  new MutationObserver(addSignInButton).observe(document.body, {childList: true, subtree: true});
</script>
"""


@router.get("/docs", include_in_schema=False)
async def swagger_ui(request: Request) -> HTMLResponse:
    app = request.app
    page = get_swagger_ui_html(
        openapi_url=app.openapi_url or "/openapi.json",
        title="BuildApp Swagger",
        swagger_ui_parameters={"persistAuthorization": True},
    )
    script = QUICK_SIGN_IN_BUTTON_SCRIPT % json.dumps(settings.SANDBOX_AUTH_PROVIDER_URL)
    return HTMLResponse(bytes(page.body).decode().replace("</body>", script + "</body>"))
