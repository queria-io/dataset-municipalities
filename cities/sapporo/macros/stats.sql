{% macro stats_integer(column) -%}
    {#- 統計表の数値列を INTEGER にする。空欄は NULL。 -#}
    try_cast(nullif(trim({{ column }}), '') as integer)
{%- endmacro %}
