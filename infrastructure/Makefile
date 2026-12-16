.PHONY: prepare up down shell

prepare:
	@test -f .env || cp .env.example .env

up:
	docker compose up -d terraform

down:
	docker compose down

shell: up
	docker compose exec terraform /bin/sh -c 'printf "%s\n" "alias tf=terraform" > /tmp/terraform-shell.rc && ENV=/tmp/terraform-shell.rc exec /bin/sh -i'
