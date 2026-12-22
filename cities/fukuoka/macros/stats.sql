{% macro stats_integer(column) -%}
    {#- 統計表の数値列を INTEGER にする。原典の '-'（該当なし）、'x'（秘匿）と空欄は NULL。 -#}
    try_cast(nullif(nullif(nullif(trim({{ column }}), ''), '-'), 'x') as integer)
{%- endmacro %}
