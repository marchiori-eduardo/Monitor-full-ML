{# sobrescreve o padrão do dbt, que criaria "staging_marts" em vez de "marts" #}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name | trim if custom_schema_name is not none else target.schema }}
{%- endmacro %}
