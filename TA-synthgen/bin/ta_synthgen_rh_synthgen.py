
import import_declare_test

from splunktaucclib.rest_handler.endpoint import (
    field,
    validator,
    RestModel,
    DataInputModel,
)
from splunktaucclib.rest_handler import admin_external, util
from splunktaucclib.rest_handler.admin_external import AdminExternalHandler
import logging

util.remove_http_proxy_env_vars()


special_fields = [
    field.RestField(
        'name',
        required=True,
        encrypted=False,
        default=None,
        validator=validator.AllOf(
            validator.Pattern(
                regex=r"""^[a-zA-Z]\w*$""", 
            ), 
            validator.String(
                max_len=100, 
                min_len=1, 
            )
        )
    )
]

fields = [
    field.RestField(
        'world',
        required=True,
        encrypted=False,
        default=None,
        validator=None
    ), 
    field.RestField(
        'interval',
        required=True,
        encrypted=False,
        default='60',
        validator=validator.Pattern(
            regex=r"""^((?:-1|\d+(?:\.\d+)?)|(([\*\d{1,2}\,\-\/]+\s){4}[\*\d{1,2}\,\-\/]+))$""", 
        )
    ), 
    field.RestField(
        'seed',
        required=True,
        encrypted=False,
        default=None,
        validator=None
    ), 
    field.RestField(
        'scale',
        required=False,
        encrypted=False,
        default='1.0',
        validator=None
    ), 
    field.RestField(
        'backfill_days',
        required=False,
        encrypted=False,
        default='7',
        validator=None
    ), 
    field.RestField(
        'backfill_max_eps',
        required=False,
        encrypted=False,
        default='2000',
        validator=None
    ), 
    field.RestField(
        'max_events_per_run',
        required=False,
        encrypted=False,
        default='1000000',
        validator=None
    ), 
    field.RestField(
        'max_seconds_per_run',
        required=False,
        encrypted=False,
        default='3600',
        validator=None
    ), 
    field.RestField(
        'output',
        required=True,
        encrypted=False,
        default='stream',
        validator=None
    ), 
    field.RestField(
        'account',
        required=False,
        encrypted=False,
        default=None,
        validator=None
    ), 
    field.RestField(
        'index_override',
        required=False,
        encrypted=False,
        default=None,
        validator=None
    ), 
    field.RestField(
        'apps',
        required=False,
        encrypted=False,
        default=None,
        validator=None
    ), 
    field.RestField(
        'reset_state',
        required=False,
        encrypted=False,
        default=0,
        validator=None
    ), 

    field.RestField(
        'disabled',
        required=False,
        validator=None
    )

]
model = RestModel(fields, name=None, special_fields=special_fields)



endpoint = DataInputModel(
    'synthgen',
    model,
)


if __name__ == '__main__':
    logging.getLogger().addHandler(logging.NullHandler())
    admin_external.handle(
        endpoint,
        handler=AdminExternalHandler,
    )
