"""Exercise the real demo sign-in with credentials issued by the initializer."""
import re

from jsrec_form.demo import IDENTITIES, login_code, provision_demo_accounts


def initialize_demo(app):
    seed = app.test_cli_runner().invoke(args=["demo-init"])
    assert seed.exit_code == 0, seed.output
    app.config["TEST_DEMO_PASSWORDS"] = dict(re.findall(r"^(DEMO-[A-Z0-9]+)  (\S+)$", seed.output, re.M))
    return seed


def restore_demo_accounts(app):
    with app.app_context():
        app.config["TEST_DEMO_PASSWORDS"] = provision_demo_accounts()


def login(client, identity="student", *, follow_redirects=False):
    account = IDENTITIES[identity]
    identifier = login_code(account)
    path = f"/{account.workspace}/login"
    assert client.get(path).status_code == 200
    with client.session_transaction() as session:
        token = session["demo_csrf"]
    return client.post(path, data={
        "csrf": token, "identifier": identifier,
        "password": client.application.config["TEST_DEMO_PASSWORDS"][identifier],
    }, follow_redirects=follow_redirects)
