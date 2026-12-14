/*
 * synthgen_activity_detail.js -- row expander for the World Explorer's
 * "Activities & formats" table.
 *
 */
require([
    'underscore',
    'jquery',
    'splunkjs/mvc',
    'splunkjs/mvc/tableview',
    'splunkjs/mvc/searchmanager',
    'splunkjs/mvc/simplexml/ready!'
], function (_, $, mvc, TableView, SearchManager) {
    'use strict';

    // The detail search, with __FORMAT__ / __WORLD__ filled in per row.
var DETAIL_SPL =
        "| rest /servicesNS/nobody/TA-synthgen/configs/conf-synthgen splunk_server=local\n" +
        "| search title=\"__FORMAT__\"\n" +
        "| fields title, token.*.replacement, token.*.replacementType, token.*.token\n" +
        "| untable title k v\n" +
        "| rex field=k \"^token\\.(?<idx>\\d+)\\.(?<what>replacement|replacementType|token)$\"\n" +
        "| where isnotnull(idx)\n" +
        "| stats first(eval(if(what==\"replacement\", v, null()))) as replacement,\n" +
        "        first(eval(if(what==\"replacementType\", v, null()))) as rtype,\n" +
        "        first(eval(if(what==\"token\", v, null()))) as pattern\n" +
        "        by idx\n" +
        "| where len(rtype)>0 AND len(pattern)>0\n" +
        "| eval tbl=if(rtype IN (\"file\",\"mvfile\",\"seqfile\"), replace(replace(replacement, \":\\d+$\", \"\"), \"^.*[/\\\\\\\\]\", \"\"), null())\n" +
        "| eval col=if(isnotnull(tbl), tonumber(replace(replacement, \"^.*:\", \"\")), null())\n" +
        "| join type=left tbl\n" +
        "    [| rest /servicesNS/nobody/TA-synthgen/configs/conf-synthgen splunk_server=local\n" +
        "    | rex field=title \"^lookup:__WORLD__:(?<lname>.+)$\"\n" +
        "    | where NOT in(lower(coalesce(disabled,\"0\")),\"1\",\"true\",\"yes\",\"t\",\"on\")\n" +
        "    | where isnotnull(lname) OR title=\"world:__WORLD__\"\n" +
        "    | eval t=coalesce(mvappend(\"hosts|\".hosts.\"|\".host_fields, \"users|\".users.\"|\".user_fields),\"lookup: \".lname.\"|\".file.\"|\".fields)\n" +
        "    | mvexpand t\n" +
        "    | rex field=t \"^(?<role>[^|]+)\\|(?<path>[^|]+)\\|(?<cols>.+)$\"\n" +
        "    | eval tbl=replace(path, \"^.*/\", \"\")\n" +
        "    | fields tbl, role, cols]\n" +
        "| eval _n=if(isnotnull(cols), mvcount(split(cols, \",\")), 0)\n" +
        "| eval field=if(_n>0 AND col>=1 AND col<=_n, mvindex(split(cols, \",\"), col-1), null())\n" +
        "| eval resolves_to=case(rtype==\"parent\", \"group 1 of this regex over the parent event's rendered text\",\n" +
        "                        isnull(tbl), \"n/a (\" . rtype . \")\",\n" +
        "                        isnull(cols), \"NO SUCH TABLE in this world\",\n" +
        "                        isnull(field), \"COLUMN \" . col . \" OUTSIDE 1..\" . _n,\n" +
        "                        1=1, role . \" . \" . field)\n" +
        "| eval reference=coalesce(tbl . \":\" . col, replacement)\n" +
        "| join type=left role, field\n" +
        "    [| inputlookup synthgen_hosts___WORLD__\n" +
        "    | eval role=\"hosts\"\n" +
        "    | inputlookup synthgen_users___WORLD__ append=t\n" +
        "    | eval role=coalesce(role,\"users\")\n" +
        "    | untable role field value\n" +
        "    | stats values(value) as v, dc(value) as dc by role field\n" +
        "    | eval samples=mvjoin(mvindex(v, 0, 2), \", \") . if(dc>3, \" ... (\" . dc . \" distinct)\", \"\")\n" +
        "    | table role, field, samples]\n" +
        "| sort num(idx)\n" +
        "| table idx, rtype, pattern, reference, resolves_to, samples\n" +
        "| appendpipe\n" +
        "    [| stats count as _c\n" +
        "    | where _c=0\n" +
        "    | eval rtype=\"(none)\", pattern=\"This format applies no token substitutions; events render from the sample unchanged.\"\n" +
        "    | table idx, rtype, pattern, reference, resolves_to, samples]";

    function cell(rowData, name) {
        var c = _.find(rowData.cells, function (x) { return x.field === name; });
        return c ? c.value : null;
    }

    var FormatDetail = TableView.BaseRowExpansionRenderer.extend({

        // An activity with no format stanza has no tokens to explain
        canRender: function (rowData) {
            return !!cell(rowData, 'format');
        },

        render: function ($container, rowData) {
            var format = cell(rowData, 'format');
            var world = mvc.Components.get('default').get('world');

            if (!world) {
                $container.append($('<div class="sg-expand-msg">No world selected.</div>'));
                return;
            }

            var spl = DETAIL_SPL
                .split('__FORMAT__').join(format)
                .split('__WORLD__').join(world);

            var key = 'sg_detail_' + (format + '_' + world).replace(/[^A-Za-z0-9_]/g, '_');
            var mgr = mvc.Components.get(key);
            if (mgr) {
                mgr.set({ search: spl });
            } else {
                mgr = new SearchManager({
                    id: key,
                    search: spl,
                    earliest_time: '-1h',
                    latest_time: 'now',
                    preview: false,
                    cache: true
                }, { tokens: false });
            }

            $container.append($(
                '<div class="sg-expand-head">Tokens for <code>' +
                _.escape(format) + '</code></div>'
            ));

            var view = new TableView({
                managerid: key,
                drilldown: 'none',
                wrap: true,
                count: 40
            });
            $container.append(view.render().el);
        }
    });

    var table = mvc.Components.get('activities_table');
    if (table) {
        table.getVisualization(function (tableView) {
            tableView.addRowExpansionRenderer(new FormatDetail());
        });
    }
});
