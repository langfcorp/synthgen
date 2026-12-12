#
# Copyright 2026 Tom Langford
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""resolve_account() reads a named HEC receiver's URL, token and TLS settings from the TA's account conf through solnlib, raising AccountError when it cannot.

Authored by Claude.
"""

APP_NAME = "TA-synthgen"

ACCOUNT_CONF = "ta_synthgen_account"

ACCOUNT_FIELDS = ("hec_url", "hec_token", "hec_verify_tls", "hec_ca_file")


class AccountError(Exception):
    pass


def resolve_account(session_key, account_name, app=APP_NAME):
    if not (account_name or "").strip():
        raise AccountError(
            "output = hec needs an account: name a HEC receiver configured on "
            "the Configuration page. Nothing is resolved for you in this mode; "
            "for the local instance, use output = stream instead."
        )
    account_name = account_name.strip()

    try:
        from solnlib import conf_manager
    except ImportError as exc:
        raise AccountError("cannot read the HEC receiver: solnlib is not importable.") from exc

    realm = f"__REST_CREDENTIAL__#{app}#configs/conf-{ACCOUNT_CONF}"
    try:
        cfm = conf_manager.ConfManager(session_key, app, realm=realm)
        stanza = cfm.get_conf(ACCOUNT_CONF).get(account_name)
    except Exception as exc:
        raise AccountError(f"cannot read HEC receiver {account_name!r}: {exc}") from exc

    if not stanza:
        raise AccountError(
            f"HEC receiver {account_name!r} is not configured -- add it on the "
            "Configuration page, or point this input at one that exists"
        )

    return {key: str(stanza.get(key, "") or "").strip() for key in ACCOUNT_FIELDS}
