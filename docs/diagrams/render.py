"""Architecture and deployment diagrams of this repo, rendered into docs/media/ by docs.yml.

    uv run --group docs python docs/diagrams/render.py      (needs Graphviz)

Nodes use the Resana product icons from the vendored design system and the Resana palette.
"""

from pathlib import Path

from diagrams import Cluster, Diagram, Edge
from diagrams.custom import Custom
from diagrams.k8s.clusterconfig import HPA
from diagrams.k8s.compute import Cronjob, Deployment, Job
from diagrams.k8s.network import Ingress, Netpol
from diagrams.k8s.podconfig import Secret
from diagrams.onprem.client import Users
from diagrams.onprem.database import Postgresql
from diagrams.onprem.inmemory import Redis
from diagrams.onprem.monitoring import Grafana, Prometheus
from diagrams.onprem.network import Envoy
from diagrams.onprem.queue import Kafka
from diagrams.onprem.security import Vault
from diagrams.programming.framework import FastAPI, NextJs
from diagrams.programming.language import Python
from diagrams.saas.chat import Telegram

PRODUCT = "fori"
TITLE = "Fori"
ROOT = Path(__file__).resolve().parents[2]
MEDIA = ROOT / "docs" / "media"
BRAND = ROOT / "packages" / "ui" / "brand"
COPPER, RED, VIOLET, SKY = "#FF9A4D", "#FF5C47", "#8B5CF6", "#38BDF8"
INK, PAPER = "#0B1020", "#F6F4EF"
GRAPH = {
    "bgcolor": PAPER,
    "fontname": "Sora",
    "fontcolor": INK,
    "fontsize": "22",
    "pad": "0.5",
    "nodesep": "0.45",
    "ranksep": "0.8",
}
NODE = {"fontname": "Sora", "fontsize": "12", "fontcolor": INK}


def brand_icon(pid: str) -> str:
    product = BRAND / "products" / pid / f"{pid}-icon-512.png"
    return str(product if product.exists() else BRAND / "png" / "resana-icon-512.png")


def box(label: str, color: str) -> Cluster:
    attrs = {"bgcolor": "#FFFFFF", "pencolor": color, "penwidth": "2", "style": "rounded"}
    return Cluster(label, graph_attr=attrs | {"fontname": "Sora", "fontcolor": INK})


def line(color: str, label: str = "", style: str = "solid") -> Edge:
    return Edge(color=color, label=label, style=style, penwidth="2", fontname="Sora")


def architecture() -> None:
    with Diagram(
        f"{TITLE} — architecture",
        filename=str(MEDIA / "architecture"),
        show=False,
        direction="LR",
        graph_attr=GRAPH | {"splines": "spline"},
        node_attr=NODE,
        outformat="png",
    ):
        candidates = Users("candidates\nad · QR poster · SMS link")
        staff = Users("branch managers\nshift leads · HQ")
        chats = Telegram("Bale · Telegram")
        core = Custom("Resana Core\nidentity · comms · files · billing", brand_icon("resana"))
        with box("apps", VIOLET):
            apply = NextJs("fori-apply\nads · apply · portal\nkar.resana.ai")
            manager = NextJs("fori-manager\nbranch PWA · HQ console")
            bot = FastAPI("fori-bot\nwebhook · 24 h chat state")
            api = FastAPI("fori-api\nREST /v1 · MCP /mcp\nscreening · distribution · analytics")
            scheduler = Python("fori-scheduler\nholds · reminders\nwaitlist · no-shows")
            workers = Python("relay · consumer\n14 CronJobs")
        with box("state", SKY):
            db = Postgresql("PostgreSQL 18\nRLS · holds · bookings\nscheduled messages")
            cache = Redis("Valkey\nrate limits · chat state")
        bus = Kafka("Kafka\nCloudEvents")
        candidates >> line(COPPER) >> apply
        staff >> line(COPPER) >> manager
        chats >> line(COPPER, "webhook") >> bot
        apply >> line(COPPER, "/v1/public") >> api
        bot >> line(COPPER, "/v1/public · service token") >> api
        manager >> line(COPPER, "typed client") >> api
        manager >> line(VIOLET, "Sign in with Resana", "dashed") >> core
        api >> line(SKY) >> db
        api >> line(SKY) >> cache
        bot >> line(SKY, style="dashed") >> cache
        scheduler >> line(SKY, "SKIP LOCKED") >> db
        workers >> line(SKY) >> db
        workers >> line(VIOLET, "outbox → fori.*") >> bus
        bus >> line(VIOLET, "core.* events", "dashed") >> workers
        scheduler >> line(RED, "SMS · reminders", "dashed") >> core
        api >> line(RED, "/platform/v1", "dashed") >> core


def deployment() -> None:
    with Diagram(
        f"{TITLE} on Kubernetes",
        filename=str(MEDIA / "deployment"),
        show=False,
        direction="TB",
        graph_attr=GRAPH | {"splines": "spline"},
        node_attr=NODE,
        outformat="png",
    ):
        gateway = Envoy("Envoy Gateway")
        core = Custom("Resana Core", brand_icon("resana"))
        bus = Kafka("Kafka")
        vault = Vault("Vault")
        messengers = Telegram("Bale · Telegram\nBot APIs")
        with box(f"namespace: {PRODUCT}  ·  oci://ghcr.io/resana-ai/charts/{PRODUCT}", VIOLET):
            route = Ingress(f"HTTPRoute\n{PRODUCT}.resana.ai\n/ · /api · /bot")
            apply_route = Ingress("HTTPRoute\nkar.resana.ai")
            with box("web (Next.js) · HPA · canary", COPPER):
                manager = Deployment(f"{PRODUCT}-manager")
                apply = Deployment(f"{PRODUCT}-apply")
            with box("api (FastAPI) · HPA · canary", SKY):
                api = Deployment(f"{PRODUCT}-api")
                bot = Deployment(f"{PRODUCT}-bot")
            with box("workers · KEDA", VIOLET):
                scheduler = Deployment(f"{PRODUCT}-scheduler")
                relay = Deployment(f"{PRODUCT}-relay")
                consumer = Deployment(f"{PRODUCT}-consumer")
                keda = HPA("KEDA\nCPU · evening cron · Kafka lag")
            with box("jobs", VIOLET):
                Cronjob("14 CronJobs\nAsia/Tehran")
                migrate = Job("migrations\nPreSync")
            with box("config & policy", RED):
                secret = Secret("ExternalSecret")
                Netpol("NetworkPolicy\ndefault deny")
            with box("state", SKY):
                db = Postgresql(f"{PRODUCT}-pg\nCloudNativePG + PgBouncer")
                cache = Redis("Valkey")
        prometheus = Prometheus("Prometheus\nSloth SLOs")
        grafana = Grafana("Grafana")
        gateway >> line(COPPER) >> [route, apply_route]
        route >> line(COPPER, "/") >> manager
        route >> line(SKY, "/api") >> api
        route >> line(SKY, "/bot") >> bot
        apply_route >> line(COPPER) >> apply
        [manager, apply, bot] >> line(COPPER) >> api
        keda >> line(VIOLET, style="dashed") >> [scheduler, consumer]
        api >> line(SKY) >> [db, cache]
        [scheduler, relay, consumer] >> line(SKY) >> db
        relay >> line(VIOLET, "outbox") >> bus
        bus >> line(VIOLET, "core.*", "dashed") >> consumer
        bot >> line(RED, "443 only", "dashed") >> messengers
        api >> line(VIOLET, "/platform/v1", "dashed") >> core
        vault >> line(RED, "ESO") >> secret
        migrate >> line(SKY, style="dashed") >> db
        api >> line(COPPER, "/metrics", "dashed") >> prometheus >> line(COPPER) >> grafana


if __name__ == "__main__":
    MEDIA.mkdir(parents=True, exist_ok=True)
    architecture()
    deployment()
