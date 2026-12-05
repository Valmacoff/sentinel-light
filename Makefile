.PHONY: test check package

test:
	python3 -m unittest discover -s tests -v

check:
	python3 -m py_compile app/server.py app/admin_auth.py tools/manage_admin.py
	node --check app/app.js
	node --check app/i18n.js
	sh -n install.sh update.sh uninstall.sh reset-admin.sh package.sh

package: test check
	./package.sh
