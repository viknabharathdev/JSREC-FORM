from flask import Blueprint, render_template

from .demo import enabled


pages = Blueprint("pages", __name__)


@pages.get("/")
def home():
    return render_template("home.html", demo_enabled=enabled())


@pages.get("/health")
def health():
    return {"status": "ok"}
