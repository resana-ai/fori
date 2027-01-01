# docker buildx bake — every image of the product, multi-arch, with SBOM and provenance.
# Native CI exports each Next image by digest before assigning the joint version tag.
variable "NATIVE_BY_DIGEST" { default = "false" }
variable "TAG" { default = "dev" }
variable "REGISTRY" { default = "ghcr.io/resana-ai/fori" }
variable "MIRROR" { default = "docker.io" }
# the CA of a TLS-intercepting proxy, mounted as the optional build secret `ca` (empty: none)
variable "BUILD_CA_FILE" { default = "deploy/docker/no-ca.pem" }

group "default" { targets = ["api", "scheduler", "bot", "manager", "apply"] }

target "_python" {
  dockerfile = "deploy/docker/python.Dockerfile"
  platforms  = ["linux/amd64", "linux/arm64"]
  attest     = ["type=provenance,mode=max", "type=sbom"]
  args       = { MIRROR = MIRROR }
  secret     = ["id=ca,src=${BUILD_CA_FILE}"]
}

target "_next" {
  dockerfile = "deploy/docker/next.Dockerfile"
  platforms  = ["linux/amd64", "linux/arm64"]
  attest     = ["type=provenance,mode=max", "type=sbom"]
  args       = { MIRROR = MIRROR }
  secret     = ["id=ca,src=${BUILD_CA_FILE}"]
}

# fori-api: the REST API, MCP server, outbox relay and event consumers (python -m fori_api)
target "api" {
  inherits = ["_python"]
  args     = { APP = "api" }
  tags     = ["${REGISTRY}/api:${TAG}"]
}

# fori-scheduler: holds, reminders, the waitlist, no-shows, rolling slots (python -m fori_scheduler)
target "scheduler" {
  inherits = ["_python"]
  args     = { APP = "scheduler" }
  tags     = ["${REGISTRY}/scheduler:${TAG}"]
}

# fori-bot: the Bale and Telegram webhook, deployed outside Iran (python -m fori_bot)
target "bot" {
  inherits = ["_python"]
  args     = { APP = "bot" }
  tags     = ["${REGISTRY}/bot:${TAG}"]
}

# fori-manager: the branch and HQ console (fori.resana.ai)
target "manager" {
  inherits = ["_next"]
  args     = { APP = "manager" }
  tags     = NATIVE_BY_DIGEST == "true" ? [] : ["${REGISTRY}/manager:${TAG}"]
}

# fori-apply: public ads, apply, booking and the applicant portal (kar.resana.ai)
target "apply" {
  inherits = ["_next"]
  args     = { APP = "apply" }
  tags     = NATIVE_BY_DIGEST == "true" ? [] : ["${REGISTRY}/apply:${TAG}"]
}
