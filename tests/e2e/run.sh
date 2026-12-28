#!/usr/bin/env bash
# End-to-end tests for the OpenStor Helm chart on a real Kubernetes cluster.
#
# CI (.github/workflows/e2e.yml) creates a kind cluster with helm/kind-action and
# runs one matrix case per job. Locally:
#
#   kind create cluster --name openstor-e2e
#   python3 -m pip install -r tests/e2e/requirements.txt
#   IMAGE_TAG=canary tests/e2e/run.sh distributed-erasure
#
# With Podman (rootless kind needs its own cgroup scope):
#
#   systemd-run --scope --user -p Delegate=yes \
#     env KIND_EXPERIMENTAL_PROVIDER=podman kind create cluster --name openstor-e2e
#
# Set PYTHON to an interpreter that has tests/e2e/requirements.txt installed
# (defaults to python3).
#
# Cases:
#   single-node-fs         1 pod, FS layout (/data), PVC data survives pod restart
#   distributed-erasure    default 4 pod / 4 drive erasure set, PDB, data survives pod restart
#   multi-pool             2 pools x 4 pods (pods 0..3 and 4..7), full S3 CRUD
#   multi-drive-empty-dir  4 drives per pod with emptyDir, /data/{0...3}, heals after pod restart
#   single-node-fs-tls     FS layout with TLS listener, Secret keys public.crt/private.key
#
# The script uses the current kubeconfig context and refuses to run unless it is
# a kind cluster (set E2E_ALLOW_NON_KIND=1 to override).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CHART_DIR="$ROOT_DIR/charts/openstor"
IMAGE_TAG="${IMAGE_TAG:-canary}"
IMAGE_REPOSITORY="${IMAGE_REPOSITORY:-ghcr.io/openstor/openstor}"
IMAGE_PULL_POLICY="${IMAGE_PULL_POLICY:-Always}"
PYTHON="${PYTHON:-python3}"
RELEASE="openstor"
NAMESPACE="openstor-e2e"
LOCAL_PORT="${E2E_LOCAL_PORT:-19000}"
ROOT_USER="e2e-admin"
ROOT_PASSWORD="${E2E_ROOT_PASSWORD:-e2e-root-password-0123456789}"
CASE="${1:-}"
WORK_DIR="${E2E_WORK_DIR:-$ROOT_DIR/artifacts/e2e/${CASE:-unknown}}"
PF_PID=""
CA_FILE=""

log() { printf '[e2e] %s\n' "$*" >&2; }
fail() { printf '[e2e] FAIL: %s\n' "$*" >&2; exit 1; }

usage() {
  cat >&2 <<'EOF'
usage: tests/e2e/run.sh <case>

cases:
  single-node-fs
  distributed-erasure
  multi-pool
  multi-drive-empty-dir
  single-node-fs-tls
EOF
}

case "$CASE" in
  single-node-fs | distributed-erasure | multi-pool | multi-drive-empty-dir | single-node-fs-tls) ;;
  "" | -h | --help)
    usage
    exit 2
    ;;
  *)
    usage
    fail "unknown case: $CASE"
    ;;
esac

mkdir -p "$WORK_DIR"

collect_diagnostics() {
  local dir="$WORK_DIR/diagnostics"
  mkdir -p "$dir"
  kubectl config current-context >"$dir/context.txt" 2>&1 || true
  kubectl -n "$NAMESPACE" get pods,pvc,svc,statefulset,pdb -o wide >"$dir/resources.txt" 2>&1 || true
  kubectl -n "$NAMESPACE" get events --sort-by=.lastTimestamp >"$dir/events.txt" 2>&1 || true
  kubectl -n "$NAMESPACE" describe pods >"$dir/pods.txt" 2>&1 || true
  kubectl -n "$NAMESPACE" logs -l "app.kubernetes.io/instance=$RELEASE" \
    --all-containers --prefix --tail=300 >"$dir/logs.txt" 2>&1 || true
}

stop_port_forward() {
  if [ -n "$PF_PID" ]; then
    kill "$PF_PID" 2>/dev/null || true
    wait "$PF_PID" 2>/dev/null || true
    PF_PID=""
  fi
}

cleanup() {
  local rc=$?
  stop_port_forward
  if [ "$rc" -ne 0 ]; then
    log "case $CASE failed (rc=$rc); collecting diagnostics in $WORK_DIR/diagnostics"
    collect_diagnostics || true
  fi
  exit "$rc"
}
trap cleanup EXIT

write_summary() {
  {
    echo "case: $CASE"
    echo "image_tag: $IMAGE_TAG"
    echo "endpoint: ${ENDPOINT:-}"
    kubectl -n "$NAMESPACE" get pods -o wide || true
    kubectl -n "$NAMESPACE" get pvc || true
    kubectl -n "$NAMESPACE" get pdb || true
  } >"$WORK_DIR/summary.txt"
}

require_kind_context() {
  local context
  context="$(kubectl config current-context 2>/dev/null || true)"
  if [ "${E2E_ALLOW_NON_KIND:-0}" != "1" ]; then
    case "$context" in
      kind-*) ;;
      *) fail "current kubeconfig context '$context' is not a kind cluster (set E2E_ALLOW_NON_KIND=1 to override)" ;;
    esac
  fi
  log "kubeconfig context: $context"
}

wait_for_cluster_dns() {
  # Kind pods resolve peer DNS names through CoreDNS; give it time before
  # installing so the first pod does not format against unreachable peers.
  kubectl -n kube-system wait --for=condition=Ready pod \
    -l k8s-app=kube-dns --timeout=120s >/dev/null 2>&1 ||
    log "warning: kube-dns pods not confirmed Ready; continuing"
}

reset_cluster_state() {
  helm --namespace "$NAMESPACE" uninstall "$RELEASE" --ignore-not-found >/dev/null 2>&1 || true
  kubectl delete namespace "$NAMESPACE" --ignore-not-found --wait=true >/dev/null 2>&1 || true
}

create_namespace_and_secret() {
  kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  kubectl -n "$NAMESPACE" create secret generic openstor-root \
    --from-literal=OPENSTOR_ROOT_USER="$ROOT_USER" \
    --from-literal=OPENSTOR_ROOT_PASSWORD="$ROOT_PASSWORD" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
}

install_chart() {
  log "installing chart $CHART_DIR as release $RELEASE in namespace $NAMESPACE (image: $IMAGE_REPOSITORY:$IMAGE_TAG)"
  helm install "$RELEASE" "$CHART_DIR" \
    --namespace "$NAMESPACE" \
    --set auth.existingSecret=openstor-root \
    --set image.repository="$IMAGE_REPOSITORY" \
    --set image.tag="$IMAGE_TAG" \
    --set image.pullPolicy="$IMAGE_PULL_POLICY" \
    "$@"
}

check_statefulset_arg() {
  local expected=$1
  kubectl -n "$NAMESPACE" get statefulset "$RELEASE" \
    -o jsonpath='{range .spec.template.spec.containers[0].args[*]}{@}{"\n"}{end}' |
    grep -Fx -- "$expected" >/dev/null ||
    fail "statefulset argument not rendered as expected: $expected"
}

check_mount_path() {
  local expected=$1
  kubectl -n "$NAMESPACE" get statefulset "$RELEASE" \
    -o jsonpath='{range .spec.template.spec.containers[0].volumeMounts[*]}{.mountPath}{"\n"}{end}' |
    grep -Fx -- "$expected" >/dev/null ||
    fail "container volumeMount not rendered as expected: $expected"
}

check_volume() {
  local expected=$1
  kubectl -n "$NAMESPACE" get statefulset "$RELEASE" \
    -o jsonpath='{range .spec.template.spec.volumes[*]}{.name}{"\n"}{end}' |
    grep -Fx -- "$expected" >/dev/null ||
    fail "pod volume not rendered as expected: $expected"
}

wait_for_pods_ready() {
  local expected=$1 deadline=$((SECONDS + 360)) total ready
  while :; do
    total="$(kubectl -n "$NAMESPACE" get pods \
      -l "app.kubernetes.io/instance=$RELEASE" --no-headers 2>/dev/null | wc -l || true)"
    ready="$(kubectl -n "$NAMESPACE" get pods \
      -l "app.kubernetes.io/instance=$RELEASE" \
      -o jsonpath='{range .items[*]}{range .status.conditions[?(@.type=="Ready")]}{.status}{"\n"}{end}{end}' 2>/dev/null |
      grep -c '^True$' || true)"
    if [ "$total" -eq "$expected" ] && [ "$ready" -eq "$expected" ]; then
      return 0
    fi
    [ "$SECONDS" -lt "$deadline" ] || fail "timed out waiting for $expected ready pods (found pods=$total ready=$ready)"
    sleep 2
  done
}

wait_for_topology() {
  local expected_pods=$1 expected_pvcs=$2
  wait_for_pods_ready "$expected_pods"

  local bound
  for _ in $(seq 1 30); do
    bound="$(kubectl -n "$NAMESPACE" get pvc \
      -l "app.kubernetes.io/instance=$RELEASE" \
      -o jsonpath='{range .items[*]}{.status.phase}{"\n"}{end}' | grep -c '^Bound$' || true)"
    [ "$bound" -eq "$expected_pvcs" ] && break
    sleep 2
  done
  [ "$bound" -eq "$expected_pvcs" ] || fail "expected $expected_pvcs bound PVCs, found $bound"
  log "topology ready: $expected_pods pods, $bound bound PVCs"
}

start_port_forward() {
  : >"$WORK_DIR/port-forward.log"
  kubectl -n "$NAMESPACE" port-forward "svc/$RELEASE" "$LOCAL_PORT:9000" \
    >"$WORK_DIR/port-forward.log" 2>&1 &
  PF_PID=$!
}

restart_port_forward() {
  stop_port_forward
  start_port_forward
}

check_health() {
  local url_prefix=$1
  shift
  local path
  for path in /openstor/health/live /openstor/health/ready /openstor/health/cluster /openstor/health/cluster/read; do
    local ok=0
    for _ in $(seq 1 30); do
      if curl -fsS --max-time 5 "$@" "${url_prefix}${path}" >/dev/null 2>&1; then
        ok=1
        break
      fi
      sleep 2
    done
    [ "$ok" -eq 1 ] || fail "health check failed: ${url_prefix}${path}"
    log "health ok: $path"
  done
}

s3_check() {
  local scheme=$1
  local command=$2
  shift 2
  E2E_S3_ENDPOINT="${scheme}://127.0.0.1:${LOCAL_PORT}" \
    E2E_S3_ACCESS_KEY="$ROOT_USER" \
    E2E_S3_SECRET_KEY="$ROOT_PASSWORD" \
    E2E_S3_CA_FILE="$CA_FILE" \
    "$PYTHON" "$ROOT_DIR/tests/e2e/s3_check.py" "$command" "$@"
}

generate_tls_certs() {
  local dir="$WORK_DIR/certs"
  mkdir -p "$dir"
  openssl req -x509 -newkey rsa:2048 -nodes \
    -keyout "$dir/ca.key" -out "$dir/ca.crt" -days 2 \
    -subj "/CN=openstor-e2e-ca" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" >/dev/null 2>&1

  cat >"$dir/leaf.cnf" <<EOF
[req]
distinguished_name = dn
req_extensions = ext
prompt = no
[dn]
CN = openstor-e2e
[ext]
subjectAltName = DNS:localhost,DNS:openstor.${NAMESPACE}.svc.cluster.local,DNS:openstor-headless.${NAMESPACE}.svc.cluster.local,DNS:*.openstor-headless.${NAMESPACE}.svc.cluster.local,IP:127.0.0.1
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
EOF

  openssl req -new -newkey rsa:2048 -nodes \
    -keyout "$dir/private.key" -out "$dir/leaf.csr" -config "$dir/leaf.cnf" >/dev/null 2>&1
  openssl x509 -req -in "$dir/leaf.csr" \
    -CA "$dir/ca.crt" -CAkey "$dir/ca.key" -CAcreateserial \
    -out "$dir/public.crt" -days 2 \
    -extfile "$dir/leaf.cnf" -extensions ext >/dev/null 2>&1
}

case_single_node_fs() {
  create_namespace_and_secret
  install_chart \
    --set server.replicas=1 \
    --set server.pools=1 \
    --set server.drivesPerNode=1 \
    --set persistence.enabled=true \
    --set persistence.size=1Gi
  check_statefulset_arg "server"
  check_statefulset_arg "--address"
  check_statefulset_arg ":9000"
  check_statefulset_arg "/data"
  wait_for_topology 1 1

  start_port_forward
  ENDPOINT="http://127.0.0.1:$LOCAL_PORT"
  check_health "$ENDPOINT"
  s3_check http seed --manifest "$WORK_DIR/seed-manifest.json"

  log "restarting pod $RELEASE-0 and verifying the persistent FS drive keeps data"
  kubectl -n "$NAMESPACE" delete pod "$RELEASE-0" --wait=true
  wait_for_topology 1 1
  restart_port_forward
  check_health "http://127.0.0.1:$LOCAL_PORT"
  s3_check http verify --manifest "$WORK_DIR/seed-manifest.json"

  write_summary
}

case_distributed_erasure() {
  create_namespace_and_secret
  # Chart defaults: server.replicas=4, pools=1, drivesPerNode=1 -> 4-drive erasure set.
  install_chart \
    --set persistence.enabled=true \
    --set persistence.size=1Gi \
    --set podDisruptionBudget.enabled=true
  local endpoint="http://openstor-{0...3}.openstor-headless.${NAMESPACE}.svc.cluster.local:9000/data"
  check_statefulset_arg "$endpoint"
  wait_for_topology 4 4
  kubectl -n "$NAMESPACE" get pdb "$RELEASE" >/dev/null || fail "expected PDB $RELEASE to be created"

  start_port_forward
  ENDPOINT="http://127.0.0.1:$LOCAL_PORT"
  check_health "$ENDPOINT"
  s3_check http seed --manifest "$WORK_DIR/seed-manifest.json"

  log "restarting pod $RELEASE-1 and verifying erasure data survives"
  kubectl -n "$NAMESPACE" delete pod "$RELEASE-1" --wait=true
  wait_for_topology 4 4
  restart_port_forward
  check_health "$ENDPOINT"
  s3_check http verify --manifest "$WORK_DIR/seed-manifest.json"

  write_summary
}

case_multi_pool() {
  create_namespace_and_secret
  install_chart \
    --set server.replicas=4 \
    --set server.pools=2 \
    --set server.drivesPerNode=1 \
    --set persistence.enabled=true \
    --set persistence.size=1Gi
  check_statefulset_arg "http://openstor-{0...3}.openstor-headless.${NAMESPACE}.svc.cluster.local:9000/data"
  check_statefulset_arg "http://openstor-{4...7}.openstor-headless.${NAMESPACE}.svc.cluster.local:9000/data"
  wait_for_topology 8 8

  start_port_forward
  ENDPOINT="http://127.0.0.1:$LOCAL_PORT"
  check_health "$ENDPOINT"
  s3_check http full

  write_summary
}

case_multi_drive_empty_dir() {
  create_namespace_and_secret
  install_chart \
    --set server.replicas=4 \
    --set server.pools=1 \
    --set server.drivesPerNode=4 \
    --set persistence.enabled=false
  check_statefulset_arg "http://openstor-{0...3}.openstor-headless.${NAMESPACE}.svc.cluster.local:9000/data/{0...3}"
  local i
  for i in 0 1 2 3; do
    check_mount_path "/data/$i"
    check_volume "data-$i"
  done
  wait_for_topology 4 0

  start_port_forward
  ENDPOINT="http://127.0.0.1:$LOCAL_PORT"
  check_health "$ENDPOINT"
  s3_check http seed --manifest "$WORK_DIR/seed-manifest.json"

  log "restarting pod $RELEASE-0 (emptyDir drives) and verifying erasure healing"
  kubectl -n "$NAMESPACE" delete pod "$RELEASE-0" --wait=true
  wait_for_topology 4 0
  restart_port_forward
  check_health "$ENDPOINT"
  s3_check http verify --manifest "$WORK_DIR/seed-manifest.json"

  write_summary
}

case_single_node_fs_tls() {
  create_namespace_and_secret
  generate_tls_certs
  kubectl -n "$NAMESPACE" create secret generic openstor-tls \
    --from-file=public.crt="$WORK_DIR/certs/public.crt" \
    --from-file=private.key="$WORK_DIR/certs/private.key" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null

  install_chart \
    --set server.replicas=1 \
    --set server.pools=1 \
    --set server.drivesPerNode=1 \
    --set persistence.enabled=true \
    --set persistence.size=1Gi \
    --set tls.enabled=true \
    --set tls.existingSecret=openstor-tls
  check_statefulset_arg "server"
  check_statefulset_arg "--certs-dir"
  check_statefulset_arg "/etc/openstor/certs"
  check_mount_path "/etc/openstor/certs"
  check_volume "certs"
  check_volume "certs-ca"
  check_mount_path "/etc/openstor/certs/CAs"
  wait_for_topology 1 1

  start_port_forward
  CA_FILE="$WORK_DIR/certs/ca.crt"
  ENDPOINT="https://127.0.0.1:$LOCAL_PORT"
  check_health "$ENDPOINT" --cacert "$CA_FILE"
  if curl -fsS --max-time 5 "http://127.0.0.1:$LOCAL_PORT/openstor/health/live" >/dev/null 2>&1; then
    fail "plaintext HTTP unexpectedly succeeded against the TLS listener"
  fi
  log "plaintext HTTP rejected by TLS listener"
  s3_check https full

  write_summary
}

require_kind_context
wait_for_cluster_dns
reset_cluster_state

case "$CASE" in
  single-node-fs) case_single_node_fs ;;
  distributed-erasure) case_distributed_erasure ;;
  multi-pool) case_multi_pool ;;
  multi-drive-empty-dir) case_multi_drive_empty_dir ;;
  single-node-fs-tls) case_single_node_fs_tls ;;
esac

log "case $CASE passed"
