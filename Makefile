NAME := formalwebapi
VERSION := v1.0.0
TAG := formalwebapi:$(VERSION)
DIR := sandbox/templates
TEMPLATE := $(DIR)/formalwebapi-$(VERSION).tar

.PHONY: setup shell test stop status clean

setup:
	cd $(DIR) && sha256sum -c formalwebapi-$(VERSION).tar.sha256
	sbx template load $(TEMPLATE)
	sbx create --name $(NAME) \
		--template $(TAG) --pull never \
		--cpus 2 --memory 4g \
		--skills off --static-mcp none shell

shell:
	sbx exec -it $(NAME) bash

test:
	sbx exec $(NAME) bash -c ' \
		export PATH="$$HOME/.elan/bin:$$PATH"; \
		lean --version && \
		lake --version && \
		python3 --version'

stop:
	sbx stop $(NAME)

status:
	sbx ls

clean:
	sbx rm --force $(NAME)