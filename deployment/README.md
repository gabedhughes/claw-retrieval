# M1: Local Ollama and Qdrant

Run these Bash commands from the repository root on the Docker host (Ubuntu
under WSL2 for the reference setup). Use Docker Engine with the Compose v2
plugin and working NVIDIA container support. Ollama reserves one NVIDIA GPU;
Qdrant uses the standard CPU image and has no GPU device request. Compose
does not pull an embedding model automatically.

| Service | Published REST endpoint | Named volume |
| --- | --- | --- |
| Ollama | `http://127.0.0.1:11434` | `ollama_data` at `/root/.ollama` |
| Qdrant | `http://127.0.0.1:6333` | `qdrant_data` at `/qdrant/storage` |

Neither service publishes an IPv6 listener or a wildcard host binding.
Qdrant gRPC is not published. Ollama does not require authentication; keep
it local. Use Docker Engine 28.0.0 or newer for localhost-only publishing:
[older engines can expose localhost-published ports to peers on the same L2
network](https://docs.docker.com/engine/network/port-publishing/).

## Configure and start

1. If no root `.env` exists, create a private copy of the template:
   `(umask 077; cp -n .env.example .env)`. In `.env`, set
   `QDRANT_API_KEY` to a high-entropy secret (for example, generate one
   locally with `openssl rand -hex 32`). Do not commit or share the file.
   Compose maps the key to Qdrant's `QDRANT__SERVICE__API_KEY` and rejects
   startup if the key is unset or empty. A value exported in the calling
   shell takes precedence over `.env`; clear any unintended override.
2. Check the local prerequisites and validate the configuration quietly:

   ```bash
   docker version --format '{{.Server.Version}}'
   docker compose version
   nvidia-smi
   docker compose --env-file .env -f deployment/compose.yaml config --quiet
   ```

   Expect the Engine and Compose versions, the host GPU, and no output
   from successful configuration validation. Use `--quiet` to avoid
   printing the resolved key.
3. Start the pinned images and check status:

   ```bash
   docker compose --env-file .env -f deployment/compose.yaml up -d
   docker compose --env-file .env -f deployment/compose.yaml ps
   ```

   If either service fails to start, check for a port conflict, unavailable
   NVIDIA container support, or a pinned image unavailable for the host
   platform. For service-level errors use
   `docker compose --env-file .env -f deployment/compose.yaml logs --tail=50 ollama qdrant`.

## Maintainer acceptance checks

### REST, authentication, and host exposure

```bash
curl --fail --silent --show-error --max-time 5 http://127.0.0.1:11434/api/version
curl --fail --silent --show-error --max-time 5 http://127.0.0.1:6333/readyz
curl --silent --show-error --max-time 5 --output /dev/null --write-out '%{http_code}\n' \
  http://127.0.0.1:6333/collections
```

Expect Ollama version JSON, a successful Qdrant readiness response, and
an authentication error (401 or 403) on the unauthenticated collection
request. Readiness alone does not prove authentication is enabled.
Verify authenticated access without putting the key in command arguments:

```bash
read -r -s -p 'Qdrant API key: ' m1_qdrant_key
printf '\n'

qdrant_curl() {
  printf 'api-key: %s\n' "$m1_qdrant_key" |
    curl --header @- --fail --silent --show-error --max-time 10 "$@"
}

qdrant_curl http://127.0.0.1:6333/collections
qdrant_curl http://127.0.0.1:6333/
```

Expect a collection list and Qdrant version metadata. Record both service
versions and the exact image references:

```bash
docker compose --env-file .env -f deployment/compose.yaml config --images
docker compose --env-file .env -f deployment/compose.yaml ps
```

Expect only `127.0.0.1:11434` and `127.0.0.1:6333` as published
endpoints. A bare container port in the output is not a host mapping.
From a trusted second machine, substitute the Docker host's reachable
non-loopback IPv4 address for `HOST_LAN_IP`:

```bash
curl --max-time 5 http://HOST_LAN_IP:11434/api/version
curl --max-time 5 http://HOST_LAN_IP:6333/readyz
```

Neither request should connect. In WSL2, check any Windows/WSL forwarding
configuration separately if the host is reachable through Windows.

### GPU and model identity

```bash
for service in ollama qdrant; do
  container_id=$(docker compose --env-file .env -f deployment/compose.yaml ps -q "$service")
  docker inspect --format '{{.Name}} {{json .HostConfig.DeviceRequests}}' "$container_id"
done
docker compose --env-file .env -f deployment/compose.yaml exec -T ollama nvidia-smi -L
```

Expect an NVIDIA GPU request with count 1 for Ollama, no device requests
for Qdrant, and one visible GPU from Ollama. If the latter command is
unavailable in the container, check Ollama's GPU detection in its logs.

When ready to download the M1 candidate model, run:

```bash
docker compose --env-file .env -f deployment/compose.yaml exec -T ollama \
  ollama pull embeddinggemma-2:270m
curl --fail --silent --show-error --max-time 5 http://127.0.0.1:11434/api/tags
```

Expect the model tag and its full digest in the JSON response. Record the
observed digest with the image references and versions; the Compose pins
cover images, not the model tag.

### Persistence and shutdown

Create an empty synthetic Qdrant collection and recreate the stack:

```bash
m1_collection="m1_persistence_check_$(date +%s)"
qdrant_curl --request PUT --header 'Content-Type: application/json' \
  --data '{"vectors":{"size":4,"distance":"Cosine"}}' \
  "http://127.0.0.1:6333/collections/$m1_collection"

docker compose --env-file .env -f deployment/compose.yaml down
docker compose --env-file .env -f deployment/compose.yaml up -d
```

Once the REST checks pass again, verify both persisted without another pull
or collection creation:

```bash
qdrant_curl "http://127.0.0.1:6333/collections/$m1_collection"
curl --fail --silent --show-error --max-time 5 http://127.0.0.1:11434/api/tags
unset m1_qdrant_key
unset -f qdrant_curl
```

Expect the same collection and model digest. To stop and remove the
containers while retaining both named volumes, run
`docker compose --env-file .env -f deployment/compose.yaml down`.
Do not add `--volumes` for normal shutdown: it would delete the stored
models and Qdrant data.

Upstream references: [Compose GPU reservations](https://docs.docker.com/compose/how-tos/gpu-support/),
[Ollama Docker](https://docs.ollama.com/docker),
[Qdrant configuration](https://qdrant.tech/documentation/guides/configuration/),
and [Qdrant security](https://qdrant.tech/documentation/guides/security/).
