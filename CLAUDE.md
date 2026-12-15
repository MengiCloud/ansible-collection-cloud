# ansible-collection-cloud

## Keep the three Mengi Cloud clients in step

Three repositories manage Mengi Cloud through its API:

- **MengiCloud/terraform-provider-mengi**: the Terraform and OpenTofu
  provider.
- **MengiCloud/pulumi-mengi**: the Pulumi provider, built from the Terraform
  provider with the Pulumi Terraform bridge.
- **MengiCloud/ansible-collection-cloud** (this one): the `mengi.cloud`
  Ansible collection, written by hand.

A change to what one of them offers is made in all three: a new option, a
changed validation or default, a new resource or module, a removed field.
Open a pull request in each and link them to one another.

- Here: the module, its unit tests (`ansible-test units`, with the
  collection at `ansible_collections/mengi/cloud`) and an entry under
  `## Unreleased` in CHANGELOG.md.
- In terraform-provider-mengi: `scripts/sync-spec.sh <mengicloud checkout>`
  when the API changed, then the resource or data source, `make generate`
  and the tests.
- In pulumi-mengi, once the Terraform change is merged:
  `make bump-tf-provider REF=<commit>`, which regenerates the schema and
  SDKs.

## Releasing

Set `version` in galaxy.yml, rename `## Unreleased` in CHANGELOG.md to that
version, and push the commit to main. Then push the tag `v<version>`: CI
runs the tests and publishes to Ansible Galaxy, and fails when the tag and
galaxy.yml disagree. A new option is a minor release, a fix a patch.
