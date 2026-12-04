{#
  With --vars '{build_schema: <name>}', every model and seed builds into that
  one schema, so a trial build writes nowhere else (used 2026-12-04 to build
  into edi_marts_strict beside the live edi_marts). Without the var, dbt's
  default naming applies: <target schema>_<custom schema>, e.g. edi_marts.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- set build_schema = var('build_schema', none) -%}
    {%- if build_schema -%}
        {{ build_schema | trim }}
    {%- elif custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ target.schema }}_{{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
