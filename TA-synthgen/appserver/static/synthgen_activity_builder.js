/*
 * synthgen_activity_builder.js -- the Activity builder wizard.
 *
 * Builds the wizard in synthgen_activity_builder.xml's mount point and talks
 * to /services/synthgen/setup/*, the same endpoint synthgen_world_builder.js
 * uses, through the same synthgen_ui.js helpers.
 */
require([
    'jquery',
    'underscore',
    '../app/TA-synthgen/synthgen_ui',
    'splunkjs/mvc/simplexml/ready!'
], function ($, _, UI) {
    'use strict';

    var $root = $('#synthgen-activity-builder');
    if (!$root.length) {
        return;
    }
    UI.accessibleNames($root);

    var state = {
        defaults: null, worlds: [], samples: [], behaviours: [], apps: [],
        worldTables: null,
        catalogue: {activities: [], formats: [], inputs: []},
        lastPreview: null, lastSplit: null,
        draft: {
            sample: '', sample_app: '', sampleText: '',
            behaviour: '', params: {}, tokens: [], binding: {},
            formatRef: ''
        }
    };

    var stepperHandle = null;
    var footerDom = null;
    var catalogueDom = null;
    var tokensDom = null;
    var previewDom = null;
    var $splitPreviewBox = null;
    var splitTimer = null;
    var previewTimer = null;

    var STEP_IDS = ['sample', 'format', 'tokens', 'behaviour', 'preview'];

    function api(method, op, body) { return UI.api(method, op, body); }
    function failure(jqXHR) { return UI.failure(jqXHR); }
    function field(name, label, note, attrs) { return UI.field(name, label, note, attrs); }
    function val(name) { return UI.val($root, name); }
    function setVal(name, value) { UI.setVal($root, name, value); }
    function message($where, level, heading, lines) { return UI.message($where, level, heading, lines); }

    function checked(name) {
        return $root.find('[data-field="' + name + '"]').prop('checked') === true;
    }
    function setChecked(name, value) {
        $root.find('[data-field="' + name + '"]').prop('checked', !!value);
    }

    function checkboxField(name, label, note) {
        var $input = $('<input type="checkbox">').attr('data-field', name);
        var $label = $('<label></label>').text(label);
        var $help = UI.helpIcon(note);
        if ($help) {
            $label.append($help);
        }
        return $('<div class="sg-field sg-field-checkbox"></div>')
            .append($label).append($input);
    }

    function selectField(name, label, note, options) {
        var $select = $('<select></select>').attr('data-field', name);
        _.each(options, function (o) {
            $select.append($('<option></option>').attr('value', o.value).text(o.text));
        });
        var $label = $('<label></label>').text(label);
        var $help = UI.helpIcon(note);
        if ($help) {
            $label.append($help);
        }
        return $('<div class="sg-field"></div>').append($label).append($select);
    }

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

    function withQuery(op, params) {
        var parts = [];
        _.each(params, function (v, k) {
            if (v !== undefined && v !== null && v !== '') {
                parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(v));
            }
        });
        return parts.length ? op + '?' + parts.join('&') : op;
    }

    function optionValue(item) {
        if (typeof item === 'string') { return item; }
        if (item && typeof item === 'object') {
            return item.format || item.spec || item.value || '';
        }
        return '';
    }
    function optionLabel(item) {
        if (typeof item === 'string') { return item; }
        if (item && typeof item === 'object') {
            return item.label || item.description || optionValue(item);
        }
        return '';
    }

    function targetApp() {
        return val('app') || (state.defaults && state.defaults.default_app) || '';
    }

    function inputsViewUrl() {
        if (window.Splunk && window.Splunk.util && window.Splunk.util.make_url) {
            return window.Splunk.util.make_url('/app/TA-synthgen/inputs');
        }
        return '../inputs';
    }

    // ------------------------------------------------------------------
    // Header
    // ------------------------------------------------------------------

    function headerSection() {
        var $s = $('<div class="sg-section"></div>');
        var $body = $('<div class="sg-section-body"></div>');

        var $worldSel = $('<select data-field="world"></select>')
            .append('<option value="">-- choose a world --</option>');
        _.each(state.worlds, function (w) {
            $worldSel.append($('<option></option>').attr('value', w.world)
                .text(w.world + ' (' + w.app + ')'));
        });
        $worldSel.on('change', onWorldChanged);

        var $apps = $('<datalist id="sg-sb-app-list"></datalist>');
        _.each(state.apps, function (app) {
            $apps.append($('<option></option>').attr('value', app.app).text(
                app.synthgen ? 'already carries synthgen conf' : ''));
        });

        var $fields = $('<div class="sg-fields"></div>')
            .append($('<div class="sg-field"></div>')
                .append('<label>World</label>').append($worldSel))
            .append(field('app', 'Write into app',
                          'An installed app, or a new name to create one. ' +
                          'Defaults to the world\'s own app.',
                          {list: 'sg-sb-app-list'}))
            .append(field('activity', 'Activity name',
                          'the stanza suffix -- becomes "<world>:<activity>"'))
            .append(field('label', 'Label', 'optional, shown instead of the stanza name'))
            .append(field('identity', 'Identity',
                          'optional, disambiguates two sources sharing a label'))
            .append(field('only', 'Only',
                          'optional match, restricting which template events this activity uses'));

        var $disabled = checkboxField('disabled', 'Disabled', 'written but not run');

        var $inputNote = $('<p class="sg-explainer sg-input-note"></p>');
        var $catalogue = $('<div class="sg-catalogue"></div>');

        $body.append($apps).append($fields).append($disabled)
            .append($inputNote).append($catalogue);

        catalogueDom = {table: $catalogue, note: $inputNote};
        return $s.append($body);
    }

    function onWorldChanged() {
        var world = val('world');
        state.worldTables = null;

        var w = _.find(state.worlds, function (x) { return x.world === world; });
        if (w && !val('app')) {
            setVal('app', w.app);
        }

        if (world) {
            api('GET', withQuery('world_tables', {world: world}))
                .done(function (result) {
                    state.worldTables = result;
                    if (stepperHandle) {
                        rebuildStep('tokens');
                        rebuildStep('behaviour');
                    }
                })
                .fail(function (jqXHR) {
                    message(catalogueDom.note, 'error',
                            'Could not load this world\'s tables:', failure(jqXHR));
                });
        }
        refreshCatalogue();
    }

    function refreshCatalogue() {
        var world = val('world');
        if (!world) {
            renderCatalogue([], []);
            return;
        }
        api('GET', withQuery('catalogue', {world: world}))
            .done(function (result) {
                state.catalogue = result || {activities: [], formats: [], inputs: []};
                renderCatalogue(state.catalogue.activities || [], state.catalogue.inputs || []);
            })
            .fail(function (jqXHR) {
                message(catalogueDom.note, 'error',
                        'Could not load the catalogue:', failure(jqXHR));
            });
    }

    function renderCatalogue(activities, inputs) {
        var $tbody = $('<tbody></tbody>');
        _.each(activities, function (row) {
            $tbody.append($('<tr></tr>')
                .append($('<td></td>').text(row.world))
                .append($('<td></td>').text(row.activity))
                .append($('<td></td>').text(row.behaviour))
                .append($('<td></td>').text(row.sample))
                .append($('<td></td>').text(row.format))
                .append($('<td></td>').text(row.app))
                .append($('<td></td>').append(
                    $('<button type="button">Edit</button>')
                        .on('click', function () { loadActivityForEdit(row); }))));
        });
        if (!activities.length) {
            $tbody.append('<tr><td colspan="7">No activities configured for this ' +
                    'world yet.</td></tr>');
        }
        var $table = $('<table class="sg-table"></table>').append(
            '<thead><tr><th>World</th><th>Activity</th><th>Behaviour</th>' +
            '<th>Sample</th><th>Format</th><th>Defined by</th><th></th></tr></thead>')
            .append($tbody);
        catalogueDom.table.empty().append($table);

        var world = val('world');
        catalogueDom.note.empty();
        if (!world) {
            return;
        }
        var live = _.find(inputs, function (i) { return i.world === world && !i.disabled; });
        if (live) {
            catalogueDom.note.text('An enabled input runs this world already (' +
                    live.name + ' in ' + live.app + ', every ' +
                    (live.interval || '?') + 's).');
        } else {
            catalogueDom.note.text('No enabled input runs this world yet. ');
            catalogueDom.note.append($('<a target="_blank" rel="noopener"></a>')
                .attr('href', inputsViewUrl()).text('Open the Inputs page'));
            catalogueDom.note.append(document.createTextNode(
                    ' to enable one -- this page does not create one.'));
        }
    }

    function loadActivityForEdit(row) {
        setVal('world', row.world);
        setVal('app', row.app);
        setVal('activity', row.activity);
        setVal('label', row.label);
        setVal('identity', row.identity);
        setVal('only', row.only);
        setChecked('disabled', row.disabled);

        state.draft.sample = row.sample;
        state.draft.sample_app = row.sample_app;
        state.draft.sampleText = '';
        state.draft.behaviour = row.behaviour;
        state.draft.params = row.params || {};

        var fmt = _.find((state.catalogue || {}).formats || [], function (b) {
            return b.stanza === row.format;
        });
        state.draft.format = fmt || {};
        state.draft.tokens = (fmt && fmt.tokens) || [];
        state.draft.formatRef =
            row.format && row.format !== ('format:' + row.world + ':' + row.activity)
                ? row.format : '';
        state.lastPreview = null;

        $root.data('ackOverlay', null);
        onWorldChanged();

        rebuildStep('format');
        rebuildStep('tokens');
        rebuildStep('behaviour');

        api('GET', withQuery('sample', {app: row.sample_app, file: row.sample}))
            .done(function (result) {
                state.draft.sampleText = result.text || '';
                rebuildStep('sample');
            })
            .fail(function () {
                state.draft.sampleText = '(could not reload the sample text)';
                rebuildStep('sample');
            });

        if (stepperHandle) {
            stepperHandle.enable(1);
            stepperHandle.enable(2);
            stepperHandle.enable(3);
            stepperHandle.enable(4);
            stepperHandle.goTo(0);
        }
        onStepChanged();
        window.scrollTo(0, 0);
    }

    // ------------------------------------------------------------------
    // Step 1 -- Sample
    // ------------------------------------------------------------------

    function stepSample() {
        var $panel = $('<div></div>');

        var $pick = $('<select></select>')
            .append('<option value="">-- choose an existing sample --</option>');
        var byApp = _.groupBy(state.samples, 'app');
        _.each(byApp, function (samples, app) {
            var $group = $('<optgroup></optgroup>').attr('label', app);
            _.each(samples, function (s) {
                $group.append($('<option></option>').attr('value', s.app + '|' + s.file)
                    .text(s.file + ' -- ' + s.bytes + ' bytes, ' + s.lines + ' lines' +
                          (s.disabled_app ? ' (app disabled)' : '')));
            });
            $pick.append($group);
        });

        var $preview = $('<div class="sg-mono sg-token-sample"></div>')
            .text('Choose a sample above, or add a new one below.');

        $pick.on('change', function () {
            var v = $pick.val();
            if (!v) { return; }
            var parts = v.split('|');
            loadSampleText(parts[0], parts[1], $preview);
        });

        var $name = field('new_sample_name', 'File name',
            (state.defaults && state.defaults.sample_name_hint) || '');
        var $text = $('<textarea rows="8" data-field="new_sample_text"></textarea>');
        var $file = $('<input type="file">');
        $file.on('change', function (e) {
            var f = e.target.files && e.target.files[0];
            if (!f) { return; }
            var reader = new FileReader();
            reader.onload = function () { setVal('new_sample_text', reader.result); };
            reader.readAsText(f);
        });

        var $result = $('<div class="sg-result"></div>');
        var $saveNew = $('<button type="button" class="sg-primary">Save this sample</button>')
            .on('click', function () { saveSample($(this), $result, false); });

        $panel
            .append($('<div class="sg-field"></div>')
                .append('<label>Existing sample</label>').append($pick))
            .append($preview)
            .append('<h4>Or add a new one</h4>')
            .append($('<div class="sg-fields"></div>').append($name))
            .append($('<div class="sg-field"></div>')
                .append('<label>Paste it, or choose a file</label>')
                .append($text).append($file))
            .append($('<div class="sg-actions"></div>').append($saveNew))
            .append($result);

        if (state.draft.sample) {
            $pick.val(state.draft.sample_app + '|' + state.draft.sample);
            $preview.text(state.draft.sampleText || '(loading…)');
        }

        return $panel;
    }

    function loadSampleText(app, file, $preview) {
        $preview.text('Loading…');
        api('GET', withQuery('sample', {app: app, file: file}))
            .done(function (result) {
                state.draft.sample = result.file || file;
                state.draft.sample_app = result.app || app;
                state.draft.sampleText = result.text || '';
                $preview.text(result.text || '');
                if (result.truncated) {
                    $preview.append($('<div class="sg-note"></div>').text(
                            '(truncated to the first ' + result.bytes + ' bytes shown)'));
                }
                if (stepperHandle) {
                    stepperHandle.enable(1);
                }
                state.lastPreview = null;
                rebuildStep('format');
                onStepChanged();
            })
            .fail(function (jqXHR) {
                $preview.text('Could not load this sample.');
                message($preview, 'error', 'Could not load the sample:', failure(jqXHR));
            });
    }

    function saveSample($button, $where, overwrite) {
        var body = {
            app: targetApp(),
            file: val('new_sample_name'),
            text: val('new_sample_text'),
            overwrite: !!overwrite
        };
        if (!body.file || !body.text) {
            message($where, 'error', 'Fill in both the file name and the text first:', []);
            return;
        }
        busy($button, true);
        api('POST', 'sample', body)
            .done(function (result) {
                state.draft.sample = result.file;
                state.draft.sample_app = result.app;
                state.draft.sampleText = body.text;
                state.samples.push({
                    app: result.app, file: result.file, path: result.path,
                    bytes: result.bytes, mtime: result.created, lines: null,
                    disabled_app: false
                });
                message($where, 'ok', 'Saved ' + result.file + ' into ' + result.app +
                        ' (' + result.bytes + ' bytes).', []);
                if (stepperHandle) {
                    stepperHandle.enable(1);
                }
                state.lastPreview = null;
                rebuildStep('sample');
                rebuildStep('format');
                onStepChanged();
            })
            .fail(function (jqXHR) {
                var payload = jqXHR.responseJSON;
                if (jqXHR.status === 409 && payload && payload.exists) {
                    var ex = payload.exists;
                    var when = ex.mtime ? new Date(ex.mtime * 1000).toString() : 'unknown';
                    var $msg = message($where, 'warn',
                            body.file + ' already exists in ' + body.app + ' (' +
                            ex.bytes + ' bytes, changed ' + when + ').', []);
                    $msg.append($('<div class="sg-actions"></div>').append(
                        $('<button type="button">Overwrite it</button>')
                            .on('click', function () { saveSample($(this), $where, true); })));
                } else {
                    message($where, 'error', 'Could not save the sample:', failure(jqXHR));
                }
            })
            .always(function () { busy($button, false); });
    }

    // ------------------------------------------------------------------
    // Step 2 -- Format
    // ------------------------------------------------------------------

    function stepFormat() {
        var $panel = $('<div></div>');
        var b = state.draft.format || {};

        function panelVal(name) {
            return $.trim($panel.find('[data-field="' + name + '"]').val() || '');
        }
        function panelSetVal(name, value) {
            $panel.find('[data-field="' + name + '"]')
                .val(value === undefined || value === null ? '' : value);
        }
        function panelSetChecked(name, value) {
            $panel.find('[data-field="' + name + '"]').prop('checked', !!value);
        }

        var $ref = $('<select data-field="format.ref"></select>')
            .append($('<option value=""></option>').text(
                    '-- write this activity its own format stanza --'));
        _.each((state.catalogue || {}).formats || [], function (binding) {
            $ref.append($('<option></option>').attr('value', binding.stanza).text(
                    binding.stanza + '  (' + (binding.sourcetype || 'no sourcetype') +
                    ', ' + ((binding.tokens || []).length) + ' tokens)'));
        });
        var $refLabel = $('<label></label>').text('Format');
        var $refHelp = UI.helpIcon(
            'Reuse a stanza another activity already defines, or write one ' +
            'for this activity alone.');
        if ($refHelp) {
            $refLabel.append($refHelp);
        }
        var $refField = $('<div class="sg-field"></div>')
            .append($refLabel)
            .append($ref);

        var $fields = $('<div class="sg-fields"></div>')
            .append(field('format.index', 'Index', '', {placeholder: 'main'}))
            .append(field('format.sourcetype', 'Sourcetype', 'required'))
            .append(field('format.source', 'Source',
                          'the event\'s source= field -- not this stanza\'s name'))
            .append(field('format.host', 'Host',
                          'a literal; blank lets a token or the cohort supply it'))
            .append(checkboxField('format.host_authoritative', 'Host is authoritative',
                    'stop a host-shaped token from overriding it'))
            .append(field('format.breaker', 'Event breaker',
                          'a regex splitting the sample into template events; blank means the whole sample is one event'))
            .append(selectField('format.sampletype', 'Sample type',
                    'raw: one event’s literal text per record. csv: each row ' +
                    'rendered against a header.',
                    [{value: '', text: '-- default: raw --'},
                     {value: 'raw', text: 'raw'},
                     {value: 'csv', text: 'csv'}]))
            .append(checkboxField('format.emit_lines', 'Emit line by line', ''))
            .append(field('format.description', 'Description', ''));

        $splitPreviewBox = $('<div class="sg-split-preview"></div>')
            .text('Choose a sample first.');

        $panel.append($refField).append($fields).append($splitPreviewBox);

        var $reused = $('<p class="sg-note sg-reused-note"></p>');
        $refField.append($reused);
        function applyRef() {
            var ref = $ref.val() || '';
            var found = _.find((state.catalogue || {}).formats || [],
                               function (binding) { return binding.stanza === ref; });
            $fields.find('input, select').prop('disabled', !!ref);
            $fields.toggleClass('sg-disabled-block', !!ref);
            $splitPreviewBox.toggle(!ref);
            if (ref && found) {
                panelSetVal('format.index', found.index);
                panelSetVal('format.sourcetype', found.sourcetype);
                panelSetVal('format.source', found.source);
                panelSetVal('format.host', found.host);
                panelSetChecked('format.host_authoritative', found.host_authoritative);
                panelSetVal('format.breaker', found.breaker);
                panelSetVal('format.sampletype', found.sampletype);
                panelSetChecked('format.emit_lines', found.emit_lines);
                panelSetVal('format.description', found.description);
                state.draft.tokens = found.tokens || [];
                state.draft.sample = found.sample || '';
                state.draft.sample_app = found.sample_app || '';
                $reused.text('Shown read-only: these belong to ' + ref +
                             ', and saving this activity will not change them.');
            } else {
                $reused.text('');
            }
            rebuildStep('sample');
            rebuildStep('tokens');
        }
        $ref.on('change', function () { applyRef(); });

        panelSetVal('format.index', b.index);
        panelSetVal('format.sourcetype', b.sourcetype);
        panelSetVal('format.source', b.source);
        panelSetVal('format.host', b.host);
        panelSetChecked('format.host_authoritative', b.host_authoritative);
        panelSetVal('format.breaker', b.breaker);
        panelSetVal('format.sampletype', b.sampletype);
        panelSetChecked('format.emit_lines', b.emit_lines);
        panelSetVal('format.description', b.description);

        $panel.find('[data-field="format.breaker"], [data-field="format.sampletype"]')
            .on('input change', function () { scheduleSplitPreview(); });

        $ref.val(state.draft.formatRef || '');
        if ($ref.val() === null) {
            $ref.val('');
        }
        applyRef();

        if (state.draft.sample && !panelVal('format.ref')) {
            scheduleSplitPreview();
        }

        return $panel;
    }

    function scheduleSplitPreview() {
        clearTimeout(splitTimer);
        splitTimer = setTimeout(refreshSplitPreview, 300);
    }

    function refreshSplitPreview() {
        if (!state.draft.sample || !$splitPreviewBox) {
            return;
        }
        api('POST', 'split_preview', {
            app: state.draft.sample_app,
            file: state.draft.sample,
            breaker: val('format.breaker'),
            sampletype: val('format.sampletype') || 'raw'
        })
            .done(function (result) {
                state.lastSplit = result;
                renderSplitPreview(result);
                if (tokensDom) {
                    rebuildStep('tokens');
                }
            })
            .fail(function (jqXHR) {
                if ($splitPreviewBox) {
                    message($splitPreviewBox, 'error', 'Could not split the sample:',
                            failure(jqXHR));
                }
            });
    }

    function renderSplitPreview(result) {
        if (!$splitPreviewBox) { return; }
        var count = result.count || 0;
        var events = result.events || [];
        $splitPreviewBox.empty()
            .append($('<p></p>').text('This sample splits into ' + count +
                    ' template event' + (count === 1 ? '' : 's') +
                    (result.truncated ? ' (showing the first few)' : '') + '.'));
        var $pre = $('<div class="sg-mono"></div>');
        _.each(events.slice(0, 5), function (ev, i) {
            $pre.append($('<div></div>').text('[' + i + '] ' + ev));
        });
        $splitPreviewBox.append($pre);
    }

    // ------------------------------------------------------------------
    // Step 3 -- Tokens
    // ------------------------------------------------------------------

    function tokenRow(token) {
        token = token || {token: '', replacementType: 'static', replacement: ''};

        var $regex = $('<input type="text" data-col="token">').val(token.token);

        var $type = $('<select data-col="replacementType"></select>');
        var offeredTypes = (state.defaults && state.defaults.replacement_types) || [];
        _.each(offeredTypes, function (t) {
            $type.append($('<option></option>').attr('value', optionValue(t))
                .text(optionLabel(t)));
        });
        $type.val(token.replacementType);
        $type.on('change', function () { $type.data('typeChanged', true); });

        var $replWrap = $('<td class="sg-token-repl"></td>');
        var $fired = $('<span class="sg-count"></span>');
        var $row;

        function buildReplacement() {
            $replWrap.empty();
            var type = $type.val();
            var $hidden = $('<input type="hidden" data-col="replacement">')
                .val(token.replacement || '');

            if (type === 'file' || type === 'mvfile' || type === 'seqfile') {
                var tables = (state.worldTables && state.worldTables.tables) || [];
                var $tableSel = $('<select></select>')
                    .append('<option value="">-- table --</option>');
                _.each(tables, function (t) {
                    $tableSel.append($('<option></option>').attr('value', t.basename)
                        .text(t.name + ' (' + t.basename + ')' +
                              (t.missing ? ' -- file missing' : '')));
                });
                var $colSel = $('<select></select>')
                    .append('<option value="">-- column --</option>');

                function syncHidden() {
                    var bn = $tableSel.val();
                    var col = $colSel.val();
                    $hidden.val(bn && col ? (bn + ':' + col) : '');
                }
                function fillColumns(basename, selectCol) {
                    $colSel.empty().append('<option value="">-- column --</option>');
                    var t = _.find(tables, function (x) { return x.basename === basename; });
                    _.each((t && t.columns) || [], function (c) {
                        $colSel.append($('<option></option>').attr('value', c.index)
                            .text(c.index + ': ' + c.name));
                    });
                    if (selectCol) {
                        $colSel.val(String(selectCol));
                    }
                }

                var sep = (token.replacement || '').lastIndexOf(':');
                if (sep > -1) {
                    var rawPath = (token.replacement || '').slice(0, sep)
                        .replace(/\\/g, '/');
                    var basename = rawPath.slice(rawPath.lastIndexOf('/') + 1);
                    var col = (token.replacement || '').slice(sep + 1);
                    if (basename && col) {
                        $tableSel.val(basename);
                        fillColumns(basename, col);
                    }
                }
                $tableSel.on('change', function () {
                    fillColumns($tableSel.val());
                    syncHidden();
                });
                $colSel.on('change', syncHidden);

                $replWrap.append($tableSel).append($colSel).append($hidden);
            } else if (type === 'timestamp' || type === 'replaytimestamp' ||
                       type === 'utctimestamp') {
                var $free = $('<input type="text" list="sg-time-formats">')
                    .val(token.replacement || '');
                $free.on('input', function () { $hidden.val($free.val()); });
                var $offset = $('<input type="text" data-col="offset" aria-label="Timestamp offset">')
                    .attr('placeholder', 'Optional offset, e.g. -3d')
                    .val(token.offset || '');
                $replWrap.append($free).append($offset).append($hidden);
            } else if (type === 'random' || type === 'rated') {
                var $free2 = $('<input type="text" list="sg-random-specs">')
                    .val(token.replacement || '');
                $free2.on('input', function () { $hidden.val($free2.val()); });
                $replWrap.append($free2).append($hidden);
            } else if (type === 'parent') {
                // The replacement is a regex run over the PARENT event's
                // rendered text; group 1 is the value. Only a `derived`
                // activity has a parent, so the preview on a root shows the
                // sample's own value and reports the token as never fired.
                var $parentRe = $('<input type="text">')
                    .attr('placeholder', 'regex over the parent event, e.g. "Id": "(0Ya[0-9A-Za-z]{15})"')
                    .val(token.replacement || '');
                $parentRe.on('input', function () { $hidden.val($parentRe.val()); });
                $replWrap.append($parentRe).append($hidden);
            } else {
                var $plain = $('<input type="text">').val(token.replacement || '');
                $plain.on('input', function () { $hidden.val($plain.val()); });
                $replWrap.append($plain).append($hidden);
            }
        }

        $type.on('change', buildReplacement);
        buildReplacement();

        var $up = $('<button type="button" title="move up">↑</button>')
            .on('click', function () {
                var $prev = $row.prev('tr.sg-token');
                if ($prev.length) { $row.insertBefore($prev); }
                scheduleTokenPreview();
            });
        var $down = $('<button type="button" title="move down">↓</button>')
            .on('click', function () {
                var $next = $row.next('tr.sg-token');
                if ($next.length) { $row.insertAfter($next); }
                scheduleTokenPreview();
            });
        var $remove = $('<button type="button" class="sg-danger">remove</button>')
            .on('click', function () { $row.remove(); scheduleTokenPreview(); });

        $row = $('<tr class="sg-token"></tr>')
            .append($('<td></td>').append($regex))
            .append($('<td class="sg-narrow"></td>').append($type))
            .append($replWrap)
            .append($('<td class="sg-tiny"></td>').append($fired))
            .append($('<td class="sg-tiny"></td>').append($up).append($down).append($remove));
        $row.data('firedEl', $fired);
        $row.data('typeEl', $type);
        $row.data('rawType', token.replacementTypeRaw || token.replacementType);
        return $row;
    }

    function fallbackTemplateText(index) {
        var events = (state.lastSplit && state.lastSplit.events) || [];
        return events[index] || '';
    }

    function stepTokens() {
        var $panel = $('<div class="sg-token-panes"></div>');

        var $left = $('<div class="sg-token-left"></div>');
        var $templateSel = $('<select></select>');
        var count = (state.lastSplit && state.lastSplit.count) || 1;
        for (var i = 0; i < count; i++) {
            $templateSel.append($('<option></option>').attr('value', i).text('event ' + i));
        }
        var $sample = $('<div class="sg-token-sample sg-mono"></div>');
        var $rendered = $('<div class="sg-token-rendered sg-mono"></div>')
                .text('Not previewed yet -- Check, or edit a token, to render this line.');
        $left.append($('<div class="sg-field"></div>')
                .append('<label>Template event shown</label>').append($templateSel))
            .append($sample)
            .append('<label class="sg-token-rendered-label">Renders as</label>')
            .append($rendered);
        $templateSel.on('change', function () {
            $sample.empty().append(renderTemplateHighlight({
                template: fallbackTemplateText(parseInt($templateSel.val(), 10) || 0),
                matches: []
            }));
            $rendered.text('Not previewed yet -- Check, or edit a token, to render this line.');
            scheduleTokenPreview();
        });

        var $right = $('<div class="sg-token-right"></div>');
        var $tbody = $('<tbody></tbody>');
        var $table = $('<table class="sg-table"></table>').append(
            '<thead><tr><th>Regex</th><th>Type</th><th>Replacement</th>' +
            '<th>Fired %</th><th></th></tr></thead>').append($tbody);
        _.each(state.draft.tokens || [], function (t) { $tbody.append(tokenRow(t)); });

        var reused = val('format.ref');
        var $add = $('<button type="button">Add a token</button>')
            .on('click', function () { $tbody.append(tokenRow()); });
        var $check = $('<button type="button">Check</button>')
            .on('click', function () {
                checkTokens($(this), $checkResult);
                runPreview();
            });
        var $checkResult = $('<div class="sg-result"></div>');

        $tbody.on('change input', 'input, select', function () { scheduleTokenPreview(); });

        var $help = $('<p class="sg-explainer"></p>').text(
                'Order matters: a later token matches text an earlier one has ' +
                'already substituted into, so the up/down arrows change what ' +
                'a regex actually sees.');
        var $checkHint = $('<p class="sg-note sg-token-check-hint"></p>').text(
                'Check validates the whole draft: the source name above and ' +
                'the behaviour on step 4 are part of that, so it reports them ' +
                'too if they are still empty.');

        $right.append($help).append($table)
            .append($('<div class="sg-actions"></div>').append($add).append($check))
            .append($checkHint)
            .append($checkResult);

        if (reused) {
            $table.find('input, select, button').prop('disabled', true);
            $add.prop('disabled', true);
            $table.addClass('sg-disabled-block');
            $help.text('These tokens belong to ' + reused + ', which this ' +
                       'source reuses. Edit that stanza by opening the source ' +
                       'that owns it.');
        }

        $panel.append($left).append($right);

        tokensDom = {sample: $sample, rendered: $rendered, templateSel: $templateSel};
        $sample.append(renderTemplateHighlight({
            template: fallbackTemplateText(0), matches: []
        }));
        if (state.lastPreview) {
            applyPreviewToTokens(state.lastPreview);
        }
        return $panel;
    }

    function checkTokens($button, $where) {
        busy($button, true);
        api('POST', 'validate_activity', collect())
            .done(function (result) {
                var byN = {};
                _.each(result.tokens || [], function (t) { byN[t.n] = t; });
                $root.find('tr.sg-token').each(function (i) {
                    var $row = $(this);
                    $row.removeClass('sg-token-status-error sg-token-status-warn')
                        .removeAttr('title');
                    var entry = byN[i];
                    if (!entry) { return; }
                    if (entry.status === 'error') {
                        $row.addClass('sg-token-status-error');
                    } else if (entry.status && entry.status !== 'ok') {
                        $row.addClass('sg-token-status-warn');
                    }
                    if (entry.warning) {
                        $row.attr('title', entry.warning);
                    }
                });
                report($where, result, 'This source is valid.');
            })
            .fail(function (jqXHR) {
                message($where, 'error', 'The check could not run:', failure(jqXHR));
            })
            .always(function () { busy($button, false); });
    }

    function renderTemplateHighlight(spans) {
        var text = (spans && spans.template) || '';
        var matches = ((spans && spans.matches) || []).slice()
            .sort(function (a, b) { return a.start - b.start; });

        var points = {0: true};
        points[text.length] = true;
        _.each(matches, function (m) {
            points[m.start] = true;
            points[m.end] = true;
        });
        var bounds = _.sortBy(_.map(_.keys(points), function (k) {
            return parseInt(k, 10);
        }), _.identity);

        var $out = $('<div></div>');
        for (var i = 0; i < bounds.length - 1; i++) {
            var start = bounds[i];
            var end = bounds[i + 1];
            if (start >= end) { continue; }
            var segment = text.slice(start, end);
            var covering = _.filter(matches, function (m) {
                return m.start <= start && m.end >= end;
            });
            if (!covering.length) {
                $out.append(document.createTextNode(segment));
                continue;
            }
            var $span = $('<span></span>').text(segment);
            _.each(covering, function (m) {
                $span.addClass('sg-token-mark sg-token-mark-' + (m.n % 6));
            });
            $span.attr('title', _.map(covering, function (m) {
                return 'token ' + m.n;
            }).join(', '));
            $out.append($span);
        }
        if (!bounds.length || !text) {
            $out.text('(nothing to show yet)');
        }
        return $out;
    }

    function applyPreviewToTokens(result) {
        if (!tokensDom) { return; }
        var spans = result.spans || {};
        if (spans.template) {
            tokensDom.sample.empty().append(renderTemplateHighlight(spans));
        }
        if (spans.rendered) {
            tokensDom.rendered.removeClass('sg-note').text(spans.rendered);
        } else if (spans.template) {
            tokensDom.rendered.addClass('sg-note').text(
                'No tokens to apply -- this line renders unchanged.');
        }

        if (spans.count && tokensDom.templateSel.find('option').length !== spans.count) {
            var current = tokensDom.templateSel.val();
            tokensDom.templateSel.empty();
            for (var i = 0; i < spans.count; i++) {
                tokensDom.templateSel.append(
                    $('<option></option>').attr('value', i).text('event ' + i));
            }
            tokensDom.templateSel.val(current || spans.index || 0);
        }

        var byN = {};
        _.each(result.tokens || [], function (t) { byN[t.n] = t; });
        $root.find('tr.sg-token').each(function (i) {
            var $row = $(this);
            var $fired = $row.data('firedEl');
            if (!$fired) { return; }
            $fired.removeClass('sg-count-zero').removeAttr('title').text('');
            var entry = byN[i];
            if (!entry) { return; }
            var pct = entry.calls
                ? Math.round((entry.substitutions / entry.calls) * 100) + '%'
                : 'no calls';
            $fired.text(pct);
            var titleParts = [entry.substitutions + ' of ' + entry.calls + ' calls fired'];
            if (entry.substitutions === 0) {
                $fired.addClass('sg-count-zero');
            }
            if (entry.warning) {
                titleParts.push(entry.warning);
            }
            $fired.attr('title', titleParts.join(' -- '));
        });
    }

    function scheduleTokenPreview() {
        clearTimeout(previewTimer);
        previewTimer = setTimeout(runPreview, 400);
    }

    // ------------------------------------------------------------------
    // Step 4 -- Behaviour
    // ------------------------------------------------------------------

    function stepBehaviour() {
        var $panel = $('<div></div>');
        var $sel = $('<select data-field="behaviour"></select>')
            .append('<option value="">-- choose a behaviour --</option>');
        _.each(state.behaviours, function (b) {
            $sel.append($('<option></option>').attr('value', b.name).text(b.name));
        });

        var $desc = $('<p class="sg-explainer"></p>');
        var $params = $('<div class="sg-fields"></div>');

        function renderParams(keepValues) {
            var b = _.find(state.behaviours, function (x) { return x.name === $sel.val(); });
            $desc.text(b ? b.description : '');
            var old = keepValues || {};
            $params.empty();
            _.each((b && b.params) || [], function (p) {
                var $input;
                if (p.key === 'cohort' || p.key === 'users') {
                    var cohorts = p.key === 'cohort'
                        ? ((state.worldTables && state.worldTables.host_cohorts) || [])
                        : ((state.worldTables && state.worldTables.user_cohorts) || []);
                    $input = $('<select></select>').append('<option value="">-- default --</option>');
                    _.each(cohorts, function (c) {
                        $input.append($('<option></option>').attr('value', c.name).text(
                                c.name + (c.error ? ' (error: ' + c.error + ')' :
                                          ' (' + c.members + ' members)')));
                    });
                } else if (p.key === 'host_kind') {
                    $input = $('<select></select>').append('<option value="">-- default --</option>');
                    _.each((state.worldTables && state.worldTables.host_kinds) || [], function (k) {
                        $input.append($('<option></option>').attr('value', k).text(k));
                    });
                } else if (p.key === 'parent') {
                    // A derived activity follows another activity of this
                    // world; offer the stanzas that exist rather than a box
                    // to spell one into. The value is the full stanza name.
                    $input = $('<select></select>').append('<option value="">-- choose the activity to follow --</option>');
                    _.each((state.worldTables && state.worldTables.activities) || [], function (a) {
                        $input.append($('<option></option>').attr('value', a.stanza).text(
                            a.stanza + ' [' + (a.behaviour || '?') + ']' +
                            (a.disabled ? ' (disabled)' : '')));
                    });
                } else {
                    $input = $('<input type="text">');
                }
                $input.attr('data-field', 'param.' + p.key);
                if (old[p.key] !== undefined) {
                    $input.val(old[p.key]);
                }
                var $label = $('<label></label>').text(p.key);
                var $paramHelp = UI.helpIcon(p.description);
                if ($paramHelp) {
                    $label.append($paramHelp);
                }
                $params.append($('<div class="sg-field"></div>').append($label).append($input));
            });
        }

        $sel.on('change', function () {
            var old = {};
            $params.find('[data-field^="param."]').each(function () {
                var $f = $(this);
                old[$f.attr('data-field').slice('param.'.length)] = $f.val();
            });
            renderParams(old);
            scheduleTokenPreview();
        });

        $panel.append($('<div class="sg-field"></div>')
                .append('<label>Behaviour</label>').append($sel))
            .append($desc).append($params);

        if (state.draft.behaviour) {
            $sel.val(state.draft.behaviour);
        }
        renderParams(state.draft.params || {});

        return $panel;
    }

    // ------------------------------------------------------------------
    // Step 5 -- Preview & save
    // ------------------------------------------------------------------

    function stepPreview() {
        var $panel = $('<div></div>');
        var $seedNote = $('<p class="sg-explainer"></p>').text(
                'This preview draws from its own seed, not the running input\'s. ' +
                'The events below and the events a live input actually emits ' +
                'will differ, even for this exact source.');
        var $refresh = $('<button type="button">Refresh preview</button>')
            .on('click', runPreview);
        var $volume = $('<div class="sg-mono"></div>').text('Not previewed yet.');
        var $log = $('<div class="sg-result"></div>');
        var $eventsWrap = $('<div></div>');

        var $saveResult = $('<div class="sg-result"></div>');
        var $save = $('<button type="button" class="sg-primary">Save this source</button>')
            .on('click', function () { saveActivity($(this), $saveResult); });

        $panel.append($seedNote)
            .append($('<div class="sg-actions"></div>').append($refresh))
            .append($volume).append($log).append($eventsWrap)
            .append($('<div class="sg-actions"></div>').append($save))
            .append($saveResult);

        previewDom = {volume: $volume, log: $log, events: $eventsWrap};
        if (state.lastPreview) {
            applyPreviewToPreviewStep(state.lastPreview);
        }
        return $panel;
    }

    function applyPreviewToPreviewStep(result) {
        if (!previewDom) { return; }
        var vol = result.volume || {};
        previewDom.volume.text('~' + (vol.events_per_day || 0) + ' events/day, ~' +
                (vol.bytes_per_day || 0) + ' bytes/day (fanout ' +
                (vol.fanout !== undefined ? vol.fanout : 1) + ').');

        if (result.log && result.log.length) {
            message(previewDom.log, 'warn', 'The engine logged:', result.log);
        } else {
            previewDom.log.empty();
        }

        var $table = $('<table class="sg-table"></table>').append(
            '<thead><tr><th>Time</th><th>Host</th><th>Sourcetype</th><th>Event</th></tr></thead>');
        var $tbody = $('<tbody></tbody>');
        _.each(result.events || [], function (ev) {
            $tbody.append($('<tr></tr>')
                .append($('<td></td>').text(ev.time || ''))
                .append($('<td></td>').text(ev.host || ''))
                .append($('<td></td>').text(ev.sourcetype || ''))
                .append($('<td></td>').append(
                    $('<div class="sg-mono sg-mono-nowrap"></div>').text(ev.event || ''))));
        });
        if (!(result.events || []).length) {
            $tbody.append('<tr><td colspan="4">No events yet -- check the sample, ' +
                    'the format settings and the tokens above.</td></tr>');
        }
        previewDom.events.empty().append($table.append($tbody));
    }

    // The one call that feeds both the Tokens step (highlighting, fired
    // counts) and the Preview & save step (the event table, the volume
    // estimate) -- see the file header for why there is only one.
    function runPreview() {
        if (!state.draft.sample || !val('world')) {
            return;
        }
        var draft = collect();
        draft.limit = 8;
        draft.template_index = tokensDom ? (parseInt(tokensDom.templateSel.val(), 10) || 0) : 0;
        api('POST', 'preview_activity', draft)
            .done(function (result) {
                state.lastPreview = result;
                applyPreviewToTokens(result);
                applyPreviewToPreviewStep(result);
            })
            .fail(function () {
                // Check (step 3) and Save (step 5) produce the same failure
            });
    }

    // ------------------------------------------------------------------
    // Reading the form into a SourceDraft
    // ------------------------------------------------------------------

    function collect() {
        var tokens = [];
        $root.find('tr.sg-token').each(function () {
            var $row = $(this);
            var read = function (col) {
                return $.trim($row.find('[data-col="' + col + '"]').val() || '');
            };
            var token = read('token');
            if (token === '') {
                return;   // a blank row somebody added and did not fill in
            }
            // Send the original literal (mvfile, replaytimestamp, ...) back
            // unless this row's Type was actually changed from the picker
            var $typeEl = $row.data('typeEl');
            var typeChanged = $typeEl && $typeEl.data('typeChanged');
            var rawType = $row.data('rawType');
            tokens.push({
                token: token,
                replacementType: (!typeChanged && rawType) ? rawType : read('replacementType'),
                replacement: read('replacement'),
                offset: read('offset')
            });
        });

        var params = {};
        $root.find('[data-field^="param."]').each(function () {
            var $f = $(this);
            var v = $.trim($f.val() || '');
            if (v !== '') {
                params[$f.attr('data-field').slice('param.'.length)] = v;
            }
        });

        var world = val('world');
        var activity = val('activity');

        return {
            app: targetApp(),
            world: world,
            activity: activity,
            acknowledge_overlay: $root.data('ackOverlay') === (world + ':' + activity),
            behaviour: val('behaviour'),
            label: val('label'),
            identity: val('identity'),
            only: val('only'),
            disabled: checked('disabled'),
            params: params,
            format_ref: val('format.ref'),
            format: {
                sample: state.draft.sample,
                sample_app: state.draft.sample_app,
                index: val('format.index'),
                sourcetype: val('format.sourcetype'),
                source: val('format.source'),
                host: val('format.host'),
                host_authoritative: checked('format.host_authoritative'),
                breaker: val('format.breaker'),
                sampletype: val('format.sampletype'),
                emit_lines: checked('format.emit_lines'),
                description: val('format.description'),
                tokens: tokens
            }
        };
    }

    function saveActivity($button, $where) {
        var draft = collect();
        busy($button, true);
        api('POST', 'activity', draft)
            .done(function (result) {
                var lines = (result.written || []).slice();
                if (result.reloaded && result.reloaded.length) {
                    lines.push('reloaded: ' + result.reloaded.join(', '));
                } else {
                    lines.push('splunkd did not reload the conf: the stanzas ' +
                               'are on disk, but a restart may be needed before ' +
                               'a running input sees them.');
                }
                if (result.app_created) {
                    lines.unshift('created the app ' + result.app +
                                  ', hidden from the app menu');
                }
                message($where, result.warnings && result.warnings.length ? 'warn' : 'ok',
                        'Saved ' + (result.stanza || (draft.world + ':' + draft.activity)) +
                        ' into ' + result.app + '.',
                        lines.concat(result.warnings || []));
                refreshCatalogue();
            })
            .fail(function (jqXHR) {
                var errors = failure(jqXHR);
                message($where, 'error', 'Not saved:', errors);
                var overlay = _.find(errors, function (e) {
                    return e.indexOf('layers a local override') !== -1;
                });
                if (overlay) {
                    $root.data('ackOverlay', draft.world + ':' + draft.activity);
                    $where.find('.sg-msg').append(
                        $('<div class="sg-actions"></div>').append(
                            $('<button type="button">Write the override anyway</button>')
                                .on('click', function () { saveActivity($(this), $where); })));
                }
            })
            .always(function () { busy($button, false); });
    }

    // ------------------------------------------------------------------
    // Assembly -- the stepper, footer
    // ------------------------------------------------------------------

    var stepBuilders = {
        sample: stepSample,
        format: stepFormat,
        tokens: stepTokens,
        behaviour: stepBehaviour,
        preview: stepPreview
    };

    function rebuildStep(id) {
        if (!stepperHandle || !stepperHandle.panels[id]) { return; }
        stepperHandle.panels[id].empty().append(stepBuilders[id]());
    }

    function canAdvance(id) {
        if (id === 'sample') { return !!state.draft.sample || !!val('format.ref'); }
        if (id === 'format') { return val('format.sourcetype') !== ''; }
        if (id === 'behaviour') { return val('behaviour') !== ''; }
        return true;
    }

    function advance() {
        var i = stepperHandle.current();
        var id = STEP_IDS[i];
        if (!canAdvance(id)) {
            footerDom.note.text(id === 'sample' ? 'Choose or add a sample first.' :
                    id === 'format' ? 'Fill in the index and sourcetype first.' :
                    'Choose a behaviour first.');
            return;
        }
        footerDom.note.text('');
        stepperHandle.enable(i + 1);
        stepperHandle.goTo(i + 1);
        onStepChanged();
    }

    function updateFooter() {
        if (!footerDom || !stepperHandle) { return; }
        var i = stepperHandle.current();
        footerDom.back.prop('disabled', i === 0);
        footerDom.next.prop('disabled', i === STEP_IDS.length - 1);
    }

    function onStepChanged() {
        updateFooter();
        if (!stepperHandle) { return; }
        var id = STEP_IDS[stepperHandle.current()];
        if (id === 'preview') {
            runPreview();
        } else if (id === 'tokens' && !state.lastPreview) {
            runPreview();
        }
    }

    function buildDatalists() {
        var $time = $('<datalist id="sg-time-formats"></datalist>');
        _.each((state.defaults && state.defaults.common_time_formats) || [], function (f) {
            $time.append($('<option></option>').attr('value', optionValue(f)).text(optionLabel(f)));
        });
        var $rand = $('<datalist id="sg-random-specs"></datalist>');
        _.each((state.defaults && state.defaults.random_specs) || [], function (r) {
            $rand.append($('<option></option>').attr('value', optionValue(r)).text(optionLabel(r)));
        });
        return $time.add($rand);
    }

    function render() {
        $root.empty();
        $root.append(buildDatalists());
        $root.append(headerSection());

        stepperHandle = UI.stepper($root, [
            {id: 'sample', label: 'Sample'},
            {id: 'format', label: 'Format'},
            {id: 'tokens', label: 'Tokens'},
            {id: 'behaviour', label: 'Behaviour'},
            {id: 'preview', label: 'Preview & save'}
        ]);

        stepperHandle.panels.sample.append(stepSample());
        stepperHandle.panels.format.append(stepFormat());
        stepperHandle.panels.tokens.append(stepTokens());
        stepperHandle.panels.behaviour.append(stepBehaviour());
        stepperHandle.panels.preview.append(stepPreview());

        var $back = $('<button type="button">Back</button>')
            .on('click', function () { stepperHandle.goTo(stepperHandle.current() - 1); onStepChanged(); });
        var $next = $('<button type="button" class="sg-primary">Next</button>')
            .on('click', advance);
        var $note = $('<span class="sg-note"></span>');
        footerDom = {back: $back, next: $next, note: $note};

        $root.append($('<div class="sg-wizard-footer"></div>')
                .append($back).append($next).append($note));
        $root.on('click', '.sg-step', onStepChanged);

        updateFooter();
    }

    $.when(
        api('GET', 'worlds'),
        api('GET', 'samples'),
        api('GET', 'behaviours'),
        api('GET', 'apps')
    ).done(function (worldsArgs, samplesArgs, behavioursArgs, appsArgs) {
        state.worlds = worldsArgs[0].worlds || [];
        state.defaults = worldsArgs[0].defaults || {};
        state.samples = samplesArgs[0].samples || [];
        state.behaviours = behavioursArgs[0].behaviours || [];
        state.apps = appsArgs[0].apps || [];
        render();
    }).fail(function (jqXHR) {
        message($root, 'error', 'Could not load the setup endpoint:', failure(jqXHR));
    });
});
