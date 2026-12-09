# mengi.cloud

An Ansible collection that manages [Mengi Cloud](https://mengi.cloud) clusters,
managed databases, secrets and deployments through the Mengi Cloud API, so a
playbook can describe them instead of scripts of your own.

Documentation: https://docs.mengi.cloud/ansible/

## Install

```bash
ansible-galaxy collection install mengi.cloud
```

Needs only ansible-core 2.15 or later: the modules use the standard library and
`ansible.module_utils.urls`.

## Modules

- `mengi.cloud.mengi_cluster`: create a cluster, reconcile its worker scaling,
  count, hosts, server type and component bundle
- `mengi.cloud.mengi_database`: create a managed database, return its host,
  port and password secret key; report drift without changing it
- `mengi.cloud.mengi_secret`: create an organization secret once (given or
  generated value)
- `mengi.cloud.mengi_deployment`: create a deployment, patch the settings that
  differ, fill in `${self.host}`
- `mengi.cloud.mengi_cluster_info`, `mengi.cloud.mengi_deployment_info`: read

Every module takes `api_key` (or `MENGI_API_KEY`) and `api_url` (or
`MENGI_API_URL`, default `https://api.mengi.cloud/api/v1`), supports check and
diff mode, and never deletes anything. `module_defaults` can set them once for
all of them through `group/mengi.cloud.mengi`.

## Development

ansible-test needs the collection at an `ansible_collections/mengi/cloud` path,
so clone it there:

```bash
git clone https://github.com/MengiCloud/ansible-collection-cloud ansible_collections/mengi/cloud
cd ansible_collections/mengi/cloud
ansible-test sanity --venv --python 3.14
ansible-test units --venv --python 3.14
```

CI runs both on every pull request, on ansible-core 2.15 to 2.22. The
collection follows semantic versioning: to release, set `version` in
`galaxy.yml`, add it to `CHANGELOG.md` and push the tag `v<version>`. CI then
publishes it to Ansible Galaxy.

## Licence

GPL-3.0-or-later, see `LICENSE`.
