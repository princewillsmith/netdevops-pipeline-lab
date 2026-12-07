# Shortcuts. Each target is one stage of the pipeline.
PY = .venv/bin/python

setup:            ## create the venv and start Batfish (bound to localhost only)
	python3 -m venv .venv && $(PY) -m pip install -q -r requirements.txt
	docker run -d --name batfish -p 127.0.0.1:9996:9996 -p 127.0.0.1:9997:9997 batfish/batfish:latest

plan:             ## validate + render + Batfish checks. Use: make plan CHANGE=changes/x.yml
	$(PY) -m pipeline plan $(if $(CHANGE),--change $(CHANGE))

deploy:           ## plan, then push to the routers only if every check passed
	$(PY) -m pipeline deploy

drift:            ## compare the live routers with network.yml
	$(PY) -m pipeline drift

test:             ## all three test stages
	$(PY) -m pytest -v tests/

down:             ## remove the routers and Batfish
	docker compose -p netdevops -f build/lab/docker-compose.yml down -v 2>/dev/null || true
	docker rm -f batfish 2>/dev/null || true
