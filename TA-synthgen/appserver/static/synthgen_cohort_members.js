/*
 * synthgen_cohort_members.js -- row expander for the World Explorer's
 * "Cohorts & usercohorts" table.
 *
 * Click a cohort row and it expands to list the inventory rows that cohort
 * resolves to: the actual machines or people behind the `members` count.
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

    var LIMIT = 1000;

    /* ---------------------------------------------------------------- *
     * match -> SPL
     * ---------------------------------------------------------------- */

    function splString(v) {
        return '"' + String(v).replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"';
    }
    function splField(f) {
        return "'" + String(f).trim().replace(/'/g, '') + "'";
    }

    function reEscape(s) {
        return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    }

    function ruleToSpl(rule, defs, stack, warn) {
        var groups = String(rule).split(' or ');
        var parts = [];
        _.each(groups, function (group) {
            var atoms = _.filter(_.map(group.split(' and '), function (a) {
                return a.trim();
            }), function (a) { return a.length > 0; });
            if (!atoms.length) { return; }
            parts.push('(' + _.map(atoms, function (a) {
                return atomToSpl(a, defs, stack, warn);
            }).join(' AND ') + ')');
        });
        return parts.length ? '(' + parts.join(' OR ') + ')' : 'false()';
    }

    function atomToSpl(atom, defs, stack, warn) {
        atom = atom.trim();
        if (atom === '*') { return 'true()'; }
        if (atom.indexOf('not ') === 0) {
            return 'NOT ' + atomToSpl(atom.slice(4), defs, stack, warn);
        }
        if (atom.charAt(0) === '@') {
            var name = atom.slice(1).trim();
            if (_.contains(stack, name)) {
                warn.push('cohort cycle at @' + name);
                return 'false()';
            }
            if (!_.has(defs, name)) {
                warn.push('unknown cohort @' + name);
                return 'false()';
            }
            return ruleToSpl(defs[name], defs, stack.concat([name]), warn);
        }
        var m = atom.match(/^([\s\S]+?) in ([\s\S]+)$/);
        if (m) {
            var field = splField(m[1]);
            return '(' + _.map(m[2].split('|'), function (v) {
                return field + '==' + splString(v.trim());
            }).join(' OR ') + ')';
        }
        m = atom.match(/^([\s\S]+?) contains ([\s\S]+)$/);
        if (m) {
            return 'match(' + splField(m[1]) + ', ' +
                splString(reEscape(m[2].trim())) + ')';
        }
        m = atom.match(/^([\s\S]+?)!=([\s\S]+)$/);
        if (m) { return splField(m[1]) + '!=' + splString(m[2].trim()); }
        m = atom.match(/^([\s\S]+?)==([\s\S]+)$/);
        if (m) { return splField(m[1]) + '==' + splString(m[2].trim()); }
        warn.push('unrecognised predicate: ' + atom);
        return 'false()';
    }

    /* ---------------------------------------------------------------- *
     * This world's cohort definitions
     *
     * `@name` is resolved against every cohort in the world, not just the
     * expanded row, so the definitions are fetched once per world and cached.
     * Rows expanded before that search returns queue on the same fetch.
     * ---------------------------------------------------------------- */

    var defsCache = {};   // world -> {host: {...}, user: {...}}
    var defsWaiting = {}; // world -> [callback]

    function fetchDefs(world, done) {
        if (defsCache[world]) { done(defsCache[world]); return; }
        if (defsWaiting[world]) { defsWaiting[world].push(done); return; }
        defsWaiting[world] = [done];

        var spl =
            '| rest /servicesNS/nobody/TA-synthgen/configs/conf-synthgen splunk_server=local\n' +
            '| rex field=title "^(?<kind>cohort|usercohort):' + world + ':(?<name>.+)$"\n' +
            '| where NOT in(lower(coalesce(disabled,"0")),"1","true","yes","t","on")\n' +
            '| where isnotnull(kind)\n' +
            '| eval rule=coalesce(match, "*")\n' +
            '| table kind, name, rule';

        var id = 'sg_cohort_defs_' + world.replace(/[^A-Za-z0-9_]/g, '_');
        var mgr = mvc.Components.get(id);
        if (!mgr) {
            mgr = new SearchManager({
                id: id,
                search: spl,
                earliest_time: '-1h',
                latest_time: 'now',
                preview: false,
                cache: true
            }, { tokens: false });
        } else {
            mgr.set({ search: spl });
        }

        // A failed defs search must still release the waiting rows, or every
        // expanded row sits on "Resolving..." forever.
        function flush(defs) {
            defsCache[world] = defs;
            _.each(defsWaiting[world] || [], function (cb) { cb(defs); });
            delete defsWaiting[world];
        }
        mgr.on('search:failed search:error search:cancelled', function () {
            if (!defsCache[world]) { flush({ host: {}, user: {} }); }
        });

        var results = mgr.data('results', { count: 0, output_mode: 'json_rows' });
        results.on('data', function () {
            var data = results.data() || {};
            var fields = data.fields || [];
            var rows = data.rows || [];
            var col = {};
            _.each(fields, function (f, i) { col[f] = i; });

            var defs = { host: {}, user: {} };
            _.each(rows, function (r) {
                var kind = r[col.kind] === 'usercohort' ? 'user' : 'host';
                defs[kind][r[col.name]] = r[col.rule];
            });
            flush(defs);
        });
    }

    /* ---------------------------------------------------------------- *
     * The expander
     * ---------------------------------------------------------------- */

    function cell(rowData, name) {
        var c = _.find(rowData.cells, function (x) { return x.field === name; });
        return c ? c.value : null;
    }

    var CohortMembers = TableView.BaseRowExpansionRenderer.extend({

        canRender: function (rowData) {
            return !!cell(rowData, 'rule') && !!cell(rowData, 'kind');
        },

        render: function ($container, rowData) {
            var name = cell(rowData, 'name');
            var kind = cell(rowData, 'kind');          // "host cohort" / "user cohort"
            var rule = cell(rowData, 'rule');
            var expected = parseInt(cell(rowData, 'members'), 10);
            var world = mvc.Components.get('default').get('world');
            var side = kind === 'user cohort' ? 'user' : 'host';

            if (!world) {
                $container.append($('<div class="sg-expand-msg">No world selected.</div>'));
                return;
            }

            var $head = $('<div class="sg-expand-head"></div>').append(
                $('<span></span>').text('Members of '),
                $('<code></code>').text(name),
                $('<span></span>').text(' — ' + rule)
            );
            $container.append($head);
            var $status = $('<div class="sg-expand-msg">Resolving...</div>');
            $container.append($status);

            fetchDefs(world, function (defs) {
                var warn = [];
                var expr = ruleToSpl(rule, defs[side], [name], warn);
                var lookup = side === 'user'
                    ? 'synthgen_users_' + world
                    : 'synthgen_hosts_' + world;

                var spl =
                    '| inputlookup ' + lookup + '\n' +
                    '| where ' + expr + '\n' +
                    '| head ' + LIMIT;

                var id = 'sg_members_' + (world + '_' + side + '_' + name)
                    .replace(/[^A-Za-z0-9_]/g, '_');
                if (mvc.Components.get(id) && mvc.Components.revokeInstance) {
                    mvc.Components.revokeInstance(id);
                }
                var mgr = new SearchManager({
                    id: id,
                    search: spl,
                    earliest_time: '-1h',
                    latest_time: 'now',
                    preview: false,
                    cache: true
                }, { tokens: false });

                mgr.on('search:done', function (properties) {
                    var got = properties && properties.content
                        ? properties.content.resultCount : null;
                    var msgs = warn.slice();
                    if (got !== null && !isNaN(expected) && got !== expected &&
                            got < LIMIT) {
                        msgs.push(
                            'this dashboard resolved ' + got + ' row(s) but the ' +
                            'engine counted ' + expected + ' -- the SPL translation ' +
                            'of `match` in synthgen_cohort_members.js disagrees with ' +
                            'world.py. Trust the engine, and fix the translation.'
                        );
                    }
                    if (msgs.length) {
                        $status.removeClass('sg-expand-msg')
                            .addClass('sg-expand-warn')
                            .text('⚠ ' + msgs.join(' / '));
                    } else {
                        $status.remove();
                    }
                });

                $container.append(new TableView({
                    managerid: id,
                    drilldown: 'none',
                    wrap: false,
                    count: 20
                }).render().el);
            });
        }
    });

    var table = mvc.Components.get('cohorts_table');
    if (table) {
        table.getVisualization(function (tableView) {
            tableView.addRowExpansionRenderer(new CohortMembers());
        });
    }
});
