/*
 * synthgen_world_builder.js -- the World builder form.
 *
 * Builds the form in synthgen_world_builder.xml's mount point and talks to
 * /services/synthgen/setup/*, which bin/synthgen_setup_rest.py serves.
 */
require([
    'jquery',
    'underscore',
    '../app/TA-synthgen/synthgen_ui',
    'splunkjs/mvc/simplexml/ready!'
], function ($, _, UI) {
    'use strict';

    var $root = $('#synthgen-setup');
    if (!$root.length) {
        return;
    }
    UI.accessibleNames($root);

    var state = {defaults: null, worlds: [], lookups: [], apps: []};
    var loadedMembers = [];

    var uiTabs = null;

    function targetApp() {
        return val('app') || state.defaults.default_app;
    }

    function endpoint(op) { return UI.endpoint(op); }
    function api(method, op, body) { return UI.api(method, op, body); }
    function failure(jqXHR) { return UI.failure(jqXHR); }
    function section(id, title, hint, collapsed) { return UI.section(id, title, hint, collapsed); }
    function field(name, label, note, attrs) { return UI.field(name, label, note, attrs); }
    function val(name) { return UI.val($root, name); }
    function setVal(name, value) { UI.setVal($root, name, value); }
    function message($where, level, heading, lines) { return UI.message($where, level, heading, lines); }

    // ------------------------------------------------------------------
    // Sections
    // ------------------------------------------------------------------

    function existingSection() {
        var $s = section('existing', 'Worlds configured here',
                         'Every world the merged synthgen.conf declares, ' +
                         'whichever app defines it.');
        var $tbody = $('<tbody></tbody>');

        _.each(state.worlds, function (world) {
            var broken = _.filter(world.cohorts, function (c) { return c.error; });
            var $row = $('<tr></tr>')
                .append($('<td></td>').text(world.world))
                .append($('<td></td>').text(world.app))
                .append($('<td></td>').text(world.hosts_missing
                        ? 'file missing' : world.hosts_count))
                .append($('<td></td>').text(world.users_missing
                        ? 'file missing' : world.users_count))
                .append($('<td></td>').text(world.cohorts.length +
                        (broken.length ? ' (' + broken.length + ' broken)' : '')))
                .append($('<td></td>').append(
                    $('<button type="button">Load</button>').on('click', function () {
                        loadWorld(world);
                    })));
            $tbody.append($row);
        });

        if (!state.worlds.length) {
            $tbody.append('<tr><td colspan="6">No worlds configured.</td></tr>');
        }

        var $table = $('<table class="sg-table"></table>').append(
            '<thead><tr><th>World</th><th>Defined by</th><th>Hosts</th>' +
            '<th>People</th><th>Cohorts</th><th></th></tr></thead>').append($tbody);
        $s.find('.sg-section-body').append($table);
        return $s;
    }

    function worldSection() {
        var $s = section('world', 'The world',
                         'Its id, and the two tables it is built on. Paths are ' +
                         'relative to the app directory.');
        var $apps = $('<datalist id="sg-app-list"></datalist>');
        _.each(state.apps, function (app) {
            $apps.append($('<option></option>').attr('value', app.app).text(
                app.synthgen ? 'already carries synthgen conf' : ''));
        });

        var $fields = $('<div class="sg-fields"></div>')
            .append(field('app', 'Write into app',
                          'An installed app, or a new name to create one.',
                          {list: 'sg-app-list',
                           value: state.defaults.default_app}))
            .append(field('world', 'World id',
                          'What a source’s world = and the input’s world argument name.'))
            .append(field('hosts', 'Hosts table', 'e.g. lookups/acme_hosts.csv'))
            .append(field('users', 'Users table', 'e.g. lookups/acme_users.csv'))
            .append(field('host_fields', 'host_fields',
                          'Column names in file order. Position is what the engine reads.'))
            .append(field('user_fields', 'user_fields',
                          'Column names in file order.'));

        var $pick = $('<select aria-label="Table already on disk"></select>').append(
            '<option value="">-- or point at a table already on disk --</option>');
        _.each(state.lookups, function (lookup, i) {
            $pick.append($('<option></option>').attr('value', i).text(
                lookup.app + '/lookups/' + lookup.file +
                '  (' + lookup.columns + ' cols, ' + lookup.rows + ' rows)'));
        });
        var $role = $('<select aria-label="Use the table as"></select>')
            .append('<option value="hosts">as the hosts table</option>')
            .append('<option value="users">as the users table</option>');
        var $use = $('<button type="button">Use it</button>').on('click', function () {
            var lookup = state.lookups[parseInt($pick.val(), 10)];
            if (!lookup) {
                return;
            }
            var role = $role.val();
            setVal(role, 'lookups/' + lookup.file);
            setVal(role === 'hosts' ? 'host_fields' : 'user_fields',
                   lookup.header.join(','));
            if (lookup.app !== targetApp()) {
                message($s.find('.sg-result'), 'warn',
                        'That table belongs to ' + lookup.app + ', and this ' +
                        'world is being written into ' + targetApp() + '. A ' +
                        'stanza resolves a relative path against the app that ' +
                        'defines it, so copy the file into ' + targetApp() +
                        '/lookups/, or write the world into ' + lookup.app +
                        ' instead.', []);
            } else {
                $s.find('.sg-result').empty();
            }
        });

        $s.find('.sg-section-body')
            .append($apps)
            .append($fields)
            .append($('<div class="sg-actions"></div>')
                .append($pick).append($role).append($use))
            .append('<div class="sg-result"></div>');
        return $s;
    }

    function inventorySection() {
        var defaults = state.defaults;
        var $s = section('inventory', 'Or generate hosts and people',
                         'Writes <world>_hosts.csv and <world>_users.csv into ' +
                         '<APP>/lookups/ and fills the boxes on The world tab.');
        var $fields = $('<div class="sg-fields"></div>')
            .append(field('hosts_count', 'Hosts', 'machines in the world',
                          {type: 'number', min: '1', value: '40'}))
            .append(field('users_count', 'People', 'including service accounts',
                          {type: 'number', min: '1', value: '25'}))
            .append(field('seed', 'Seed',
                          'Same seed, same world. Defaults to the world id.'))
            .append(field('domain', 'AD domain', '', {value: defaults.domain}))
            .append(field('ip_prefix', 'IP prefix', 'the first two octets',
                          {value: defaults.ip_prefix}))
            .append(field('privileged_ratio', 'Privileged ratio',
                          'of the human accounts',
                          {type: 'number', step: '0.01',
                           value: String(defaults.privileged_ratio)}))
            .append(field('service_ratio', 'Service account ratio',
                          'of the whole user table',
                          {type: 'number', step: '0.01',
                           value: String(defaults.service_ratio)}));

        var $go = $('<button type="button" class="sg-primary">Generate the tables</button>')
            .on('click', function () { generate($(this), $s.find('.sg-result')); });

        $s.find('.sg-section-body')
            .append($('<p class="sg-explainer"></p>').text(
                'The generated tables use the column layout the built-in ' +
                'behaviours understand, and are drawn from the seed alone: ' +
                'regenerating with the same seed rewrites the same files, and ' +
                'growing the inventory leaves the rows already in it exactly as ' +
                'they were.'))
            .append($fields)
            .append($('<div class="sg-actions"></div>').append($go))
            .append('<div class="sg-result"></div>');
        return $s;
    }

    function scheduleSection() {
        var $s = section('schedule', 'The working day',
                         'Clear a box to restore the built-in default shown in it.');
        var $fields = $('<div class="sg-fields"></div>');
        _.each(state.defaults.schedule_defaults, function (value, key) {
            $fields.append(field('sched.' + key, key, '',
                                 {placeholder: String(value)}));
        });
        $s.find('.sg-section-body').append($fields);
        return $s;
    }

    function cohortRow(cohort) {
        cohort = cohort || {kind: 'cohort', name: '', match: '', description: ''};
        var $kind = $('<select></select>')
            .append('<option value="cohort">hosts</option>')
            .append('<option value="usercohort">users</option>')
            .val(cohort.kind);
        var $row = $('<tr class="sg-cohort"></tr>')
            .append($('<td class="sg-tiny"></td>').append($kind))
            .append($('<td class="sg-narrow"></td>').append(
                $('<input type="text" data-col="name">').val(cohort.name)))
            .append($('<td></td>').append(
                $('<input type="text" data-col="match">').val(cohort.match)))
            .append($('<td></td>').append(
                $('<input type="text" data-col="description">').val(cohort.description)))
            .append($('<td class="sg-tiny"></td>').append(
                $('<span class="sg-count"></span>')))
            .append($('<td class="sg-tiny"></td>').append(
                $('<button type="button" class="sg-danger">remove</button>')
                    .on('click', function () { $row.remove(); })));
        $row.data('kindEl', $kind);
        return $row;
    }

    function cohortsSection() {
        var $s = section('cohorts', 'Cohorts',
                         'Device assignment requires a host cohort named endpoints ' +
                         'and a user cohort named interactive. Use the starter ' +
                         'cohorts to create both.');
        var $tbody = $('<tbody></tbody>');
        var $table = $('<table class="sg-table"></table>').append(
            '<thead><tr><th>Table</th><th>Name</th><th>Match</th>' +
            '<th>Description</th><th>Members</th><th></th></tr></thead>')
            .append($tbody);

        var $add = $('<button type="button">Add a cohort</button>')
            .on('click', function () { $tbody.append(cohortRow()); });
        var $starter = $('<button type="button">Load the starter set</button>')
            .on('click', function () {
                $tbody.empty();
                _.each(state.defaults.starter_cohorts, function (cohort) {
                    $tbody.append(cohortRow(cohort));
                });
            });
        var $test = $('<button type="button">Test</button>')
            .on('click', function () { validate($(this), $s.find('.sg-result')); });

        var $help = $('<p class="sg-explainer"></p>').html(
            'A match is an OR of AND-groups. An atom is <code>*</code>, ' +
            '<code>field == v</code>, <code>field != v</code>, ' +
            '<code>field in a|b|c</code>, <code>field contains s</code>, ' +
            '<code>@othercohort</code> or <code>not @othercohort</code>. ' +
            'Test resolves every one of them against the real tables, before ' +
            'anything is saved.');

        $s.find('.sg-section-body')
            .append($help)
            .append($table)
            .append($('<div class="sg-actions"></div>')
                .append($add).append($starter).append($test))
            .append('<div class="sg-result"></div>');
        return $s;
    }

    function lookupRow(lookup) {
        lookup = lookup || {name: '', file: '', fields: '', description: ''};

        var $file = $('<input type="text" data-col="file">').val(lookup.file);
        var $fields = $('<input type="text" data-col="fields">').val(lookup.fields);

        var $pick = $('<select></select>').append(
            '<option value="">-- CSV already in the target app --</option>');
        _.each(state.lookups, function (l) {
            if (l.app !== targetApp()) {
                return;
            }
            $pick.append($('<option></option>').attr('value', l.file).text(
                l.file + ' (' + l.columns + ' cols, ' + l.rows + ' rows)'));
        });
        $pick.on('change', function () {
            var chosen = $pick.val();
            if (!chosen) {
                return;
            }
            $file.val(chosen);
            var match = _.find(state.lookups, function (l) {
                return l.app === targetApp() && l.file === chosen;
            });
            if (match && match.header) {
                $fields.val(match.header.join(','));
            }
        });

        var $row = $('<tr class="sg-lookup"></tr>')
            .append($('<td class="sg-narrow"></td>').append(
                $('<input type="text" data-col="name">').val(lookup.name)))
            .append($('<td></td>').append($pick).append($file))
            .append($('<td></td>').append($fields))
            .append($('<td></td>').append(
                $('<input type="text" data-col="description">').val(lookup.description)))
            .append($('<td class="sg-tiny"></td>').append(
                $('<button type="button" class="sg-danger">remove</button>')
                    .on('click', function () { $row.remove(); })));
        return $row;
    }

    function lookupsSection() {
        var $s = section('lookups', 'Lookups',
                         'Extra CSVs this world registers besides the hosts and ' +
                         'users tables, for a behaviour or a token replacement ' +
                         'that draws from a lookup of its own.');
        var $tbody = $('<tbody></tbody>');
        var $table = $('<table class="sg-table"></table>').append(
            '<thead><tr><th>Name</th><th>File</th><th>Fields</th>' +
            '<th>Description</th><th></th></tr></thead>').append($tbody);

        var $add = $('<button type="button">Add a lookup</button>')
            .on('click', function () { $tbody.append(lookupRow()); });
        var $test = $('<button type="button">Test</button>')
            .on('click', function () { validate($(this), $s.find('.sg-result')); });

        var $help = $('<p class="sg-explainer"></p>').text(
            'Fields must list exactly as many columns as the file’s widest ' +
            'row -- the count is what the engine checks, not the names. A ' +
            'weight column makes draws from this table weighted rather than ' +
            'uniform.');

        $s.find('.sg-section-body')
            .append($help)
            .append($table)
            .append($('<div class="sg-actions"></div>').append($add).append($test))
            .append('<div class="sg-result"></div>');
        return $s;
    }

    function renderReview($panel) {
        var draft = collect();
        var defaults = state.defaults;

        function tableSummary(name) {
            var path = draft[name];
            if (!path) {
                return '(not set)';
            }
            var basename = path.split('/').pop();
            var known = _.find(state.lookups, function (l) {
                return l.app === draft.app && l.file === basename;
            });
            return path + (known ? ' -- ' + known.rows + ' rows' :
                                    ' -- row count unknown until checked');
        }

        var scheduleKeys = _.keys(defaults.schedule_defaults || {});
        var changed = _.filter(scheduleKeys, function (key) {
            return draft.schedule[key] !== undefined &&
                   Number(draft.schedule[key]) !== Number(defaults.schedule_defaults[key]);
        }).length;

        var $dl = $('<dl class="sg-review"></dl>')
            .append('<dt>Target app</dt>')
            .append($('<dd></dd>').text(draft.app))
            .append('<dt>World id</dt>')
            .append($('<dd></dd>').text(draft.world || '(not set)'))
            .append('<dt>Hosts table</dt>')
            .append($('<dd></dd>').text(tableSummary('hosts')))
            .append('<dt>Users table</dt>')
            .append($('<dd></dd>').text(tableSummary('users')))
            .append('<dt>Working day</dt>')
            .append($('<dd></dd>').text(changed + ' of ' + scheduleKeys.length +
                    ' schedule keys set away from the built-in default'));

        var $cohorts = $('<ul></ul>');
        if (!draft.cohorts.length) {
            $cohorts.append('<li>none defined</li>');
        }
        _.each(draft.cohorts, function (cohort) {
            var $row = findCohortRow(cohort);
            var count = $row ? $.trim($row.find('.sg-count').text()) : '';
            $cohorts.append($('<li></li>').text(
                (cohort.kind === 'usercohort' ? 'people: ' : 'hosts: ') + cohort.name +
                (count ? ' (' + count + ')' : ' (not checked)')));
        });

        var $lookups = $('<ul></ul>');
        if (!draft.lookups.length) {
            $lookups.append('<li>none defined</li>');
        }
        _.each(draft.lookups, function (lookup) {
            var fieldCount = lookup.fields ?
                _.filter(lookup.fields.split(','), function (f) {
                    return $.trim(f) !== '';
                }).length : 0;
            $lookups.append($('<li></li>').text(
                lookup.name + ' -- ' + (lookup.file || '(no file)') +
                ' (' + fieldCount + ' field' + (fieldCount === 1 ? '' : 's') + ')'));
        });

        var $result = $('<div class="sg-result"></div>');
        $panel.empty()
            .append($dl)
            .append('<h4>Cohorts</h4>').append($cohorts)
            .append('<h4>Lookups</h4>').append($lookups)
            .append(actions($result))
            .append($result);
    }

    function findCohortRow(cohort) {
        var found = null;
        $root.find('tr.sg-cohort').each(function () {
            var $r = $(this);
            if ($r.data('kindEl').val() === cohort.kind &&
                    $.trim($r.find('[data-col="name"]').val() || '') === cohort.name) {
                found = $r;
                return false;
            }
        });
        return found;
    }

    function actions($where) {
        var $save = $('<button type="button" class="sg-primary">Save this world</button>')
            .on('click', function () { save($(this), $where); });
        var $check = $('<button type="button">Check without saving</button>')
            .on('click', function () { validate($(this), $where); });
        return $('<div class="sg-actions"></div>').append($save).append($check);
    }

    // ------------------------------------------------------------------
    // Reading the form, and putting a world back into it
    // ------------------------------------------------------------------

    function collect() {
        var schedule = {};
        _.each(_.keys(state.defaults.schedule_defaults), function (key) {
            var value = val('sched.' + key);
            if (value !== '') {
                schedule[key] = value;
            }
        });

        var cohorts = [];
        $root.find('tr.sg-cohort').each(function () {
            var $row = $(this);
            var read = function (col) {
                return $.trim($row.find('[data-col="' + col + '"]').val() || '');
            };
            var name = read('name');
            var match = read('match');
            if (name === '' && match === '') {
                return;   // a blank row somebody added and did not fill in
            }
            cohorts.push({
                kind: $row.data('kindEl').val(),
                name: name,
                match: match,
                description: read('description')
            });
        });

        var lookups = [];
        $root.find('tr.sg-lookup').each(function () {
            var $row = $(this);
            var read = function (col) {
                return $.trim($row.find('[data-col="' + col + '"]').val() || '');
            };
            var name = read('name');
            var file = read('file');
            if (name === '' && file === '') {
                return;   // a blank row somebody added and did not fill in
            }
            lookups.push({
                name: name,
                file: file,
                fields: read('fields'),
                description: read('description')
            });
        });

        return {
            app: targetApp(),
            world: val('world'),
            hosts: val('hosts'),
            users: val('users'),
            host_fields: val('host_fields'),
            user_fields: val('user_fields'),
            schedule: schedule,
            cohorts: cohorts,
            lookups: lookups,
            loaded_members: loadedMembers,
            acknowledge_overlay: $root.data('ackOverlay') === val('world')
        };
    }

    function memberNames(world) {
        return _.map(world.cohorts, function (c) {
            return c.kind + ':' + world.world + ':' + c.name;
        }).concat(_.map(world.lookups, function (l) {
            return 'lookup:' + world.world + ':' + l.name;
        }));
    }

    function loadWorld(world) {
        loadedMembers = memberNames(world);
        setVal('world', world.world);
        setVal('hosts', world.hosts);
        setVal('users', world.users);
        setVal('host_fields', world.host_fields);
        setVal('user_fields', world.user_fields);
        setVal('seed', world.world);

        _.each(_.keys(state.defaults.schedule_defaults), function (key) {
            setVal('sched.' + key, world.schedule[key] || '');
        });

        var $tbody = $root.find('[data-section="cohorts"] tbody').empty();
        _.each(world.cohorts, function (cohort) {
            $tbody.append(cohortRow(cohort));
        });
        showCounts(world.cohorts);

        var $lookupsBody = $root.find('[data-section="lookups"] tbody').empty();
        _.each(world.lookups || [], function (lookup) {
            $lookupsBody.append(lookupRow(lookup));
        });

        $root.data('ackOverlay', null);
        setVal('app', world.app);
        message($root.find('.sg-save-result'), 'ok',
                'Loaded ' + world.world + ' from ' + world.app +
                '. Saving updates it in place; change the target app above to ' +
                'write an override instead.', []);
        if (uiTabs) {
            uiTabs.show('world');
        }
        window.scrollTo(0, 0);
    }

    function showCounts(cohorts) {
        var byKey = {};
        _.each(cohorts, function (cohort) {
            byKey[cohort.kind + '' + cohort.name] = cohort;
        });
        $root.find('tr.sg-cohort').each(function () {
            var $row = $(this);
            var key = $row.data('kindEl').val() + '' +
                      $.trim($row.find('[data-col="name"]').val() || '');
            var found = byKey[key];
            var $count = $row.find('.sg-count')
                .removeClass('sg-count-zero sg-count-bad').removeAttr('title').text('');
            if (!found) {
                return;
            }
            if (found.error) {
                $count.addClass('sg-count-bad').text('error').attr('title', found.error);
            } else if (found.members === 0) {
                $count.addClass('sg-count-zero').text('0');
            } else if (found.members !== undefined) {
                $count.text(found.members);
            }
        });
    }

    // ------------------------------------------------------------------
    // What the buttons do
    // ------------------------------------------------------------------

    function busy($button, on) {
        $button.prop('disabled', on);
    }

    function report($where, result, okText) {
        if (result.errors && result.errors.length) {
            message($where, 'error', 'Not valid yet:', result.errors);
        } else if (result.warnings && result.warnings.length) {
            message($where, 'warn', okText + ' Worth a look:', result.warnings);
        } else {
            message($where, 'ok', okText, []);
        }
    }

    function validate($button, $where) {
        busy($button, true);
        api('POST', 'validate', collect())
            .done(function (result) {
                showCounts(result.cohorts || []);
                report($where, result, 'This world is valid.');
            })
            .fail(function (jqXHR) {
                message($where, 'error', 'The check could not run:', failure(jqXHR));
            })
            .always(function () { busy($button, false); });
    }

    function generate($button, $where) {
        var draft = collect();
        if (!draft.world) {
            message($where, 'error', 'Give the world an id first:',
                    ['the generated tables are named after it.']);
            return;
        }
        draft.seed = val('seed') || draft.world;
        draft.hosts_count = val('hosts_count');
        draft.users_count = val('users_count');
        draft.domain = val('domain');
        draft.ip_prefix = val('ip_prefix');
        draft.privileged_ratio = val('privileged_ratio');
        draft.service_ratio = val('service_ratio');

        busy($button, true);
        api('POST', 'generate_inventory', draft)
            .done(function (result) {
                setVal('hosts', 'lookups/' + result.hosts_path.split('/').pop());
                setVal('users', 'lookups/' + result.users_path.split('/').pop());
                setVal('host_fields', result.host_fields);
                setVal('user_fields', result.user_fields);
                if (!$root.find('tr.sg-cohort').length) {
                    var $tbody = $root.find('[data-section="cohorts"] tbody');
                    _.each(state.defaults.starter_cohorts, function (cohort) {
                        $tbody.append(cohortRow(cohort));
                    });
                }
                message($where, 'ok',
                        'Wrote ' + result.hosts + ' hosts and ' + result.users +
                        ' people. The world above now points at them.', []);
            })
            .fail(function (jqXHR) {
                message($where, 'error', 'Could not generate:', failure(jqXHR));
            })
            .always(function () { busy($button, false); });
    }

    function save($button, $where) {
        var draft = collect();
        busy($button, true);
        api('POST', 'world', draft)
            .done(function (result) {
                loadedMembers = memberNames(draft);
                showCounts(result.cohorts || []);
                var lines = (result.written || []).slice();
                if (result.reloaded && result.reloaded.length) {
                    lines.push('reloaded: ' + result.reloaded.join(', '));
                } else {
                    lines.push('splunkd did not reload the conf: the stanzas ' +
                               'are on disk, but a restart may be needed ' +
                               'before a running input sees them.');
                }
                if (result.app_created) {
                    lines.unshift('created the app ' + result.app +
                                  ', hidden from the app menu');
                }
                message($where,
                        result.warnings && result.warnings.length ? 'warn' : 'ok',
                        'Saved world ' + draft.world + ' into ' + result.app + '.',
                        lines.concat(result.warnings || []));
                refresh();
            })
            .fail(function (jqXHR) {
                var errors = failure(jqXHR);
                message($where, 'error', 'Not saved:', errors);
                var overlay = _.find(errors, function (error) {
                    return error.indexOf('layers an override') !== -1;
                });
                if (overlay) {
                    $root.data('ackOverlay', draft.world);
                    $where.find('.sg-msg').append(
                        $('<div class="sg-actions"></div>').append(
                            $('<button type="button">Write the override anyway</button>')
                                .on('click', function () { save($(this), $where); })));
                }
            })
            .always(function () { busy($button, false); });
    }

    // ------------------------------------------------------------------
    // Assembly
    // ------------------------------------------------------------------

    function render() {
        $root.empty();

        uiTabs = UI.tabs($root, [
            {id: 'existing', label: 'Worlds',
             hint: 'Everything already configured here.'},
            {id: 'world', label: 'The world',
             hint: 'Its id, tables and field lists.'},
            {id: 'inventory', label: 'Hosts & people',
             hint: 'Generate the two tables from a seed instead.'},
            {id: 'schedule', label: 'Working day',
             hint: 'The 28 schedule keys behaviours read.'},
            {id: 'cohorts', label: 'Cohorts',
             hint: 'Named, rule-filtered views over the tables.'},
            {id: 'lookups', label: 'Lookups',
             hint: 'Extra CSVs a source can draw from.'},
            {id: 'review', label: 'Review',
             hint: 'A read-only summary of the draft.'}
        ], function (id) {
            if (id === 'review') {
                renderReview(uiTabs.panels.review);
            }
        });

        uiTabs.panels.existing.append(existingSection());
        uiTabs.panels.world.append(worldSection());
        uiTabs.panels.inventory.append(inventorySection());
        uiTabs.panels.schedule.append(scheduleSection());
        uiTabs.panels.cohorts.append(cohortsSection());
        uiTabs.panels.lookups.append(lookupsSection());
        // uiTabs.panels.review is filled by renderReview() on first show.

        var $footerResult = $('<div class="sg-save-result"></div>');
        $root.append($('<div class="sg-form-footer"></div>')
                .append(actions($footerResult)))
            .append($footerResult);
    }

    function refresh() {
        api('GET', 'worlds').done(function (result) {
            state.worlds = result.worlds || [];
            $root.find('[data-section="existing"]').replaceWith(existingSection());
        });
    }

    $.when(api('GET', 'worlds'), api('GET', 'lookups'), api('GET', 'apps'))
        .done(function (worldsArgs, lookupsArgs, appsArgs) {
            state.worlds = worldsArgs[0].worlds || [];
            state.defaults = worldsArgs[0].defaults;
            state.lookups = lookupsArgs[0].lookups || [];
            state.apps = appsArgs[0].apps || [];
            render();
        })
        .fail(function (jqXHR) {
            message($root, 'error', 'Could not load the setup endpoint:',
                    failure(jqXHR));
        });
});
