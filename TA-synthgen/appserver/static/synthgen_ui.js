/*
 * synthgen_ui.js -- shared browser-side plumbing for the setup pages
 * (synthgen_world_builder.js and synthgen_activity_builder.js).
 */
define(['jquery', 'underscore'], function ($, _) {
    'use strict';

    // ------------------------------------------------------------------
    // Talking to the endpoint
    // ------------------------------------------------------------------

    function endpoint(op) {
        var path = '/splunkd/__raw/services/synthgen/setup/' + op;
        if (window.Splunk && window.Splunk.util && window.Splunk.util.make_url) {
            return window.Splunk.util.make_url(path);
        }
    }

    function formKey() {
        if (typeof window.getFormKey === 'function') {
            return window.getFormKey();
        }
        var found = document.cookie.match(/splunkweb_csrf_token_\d+=([^;]+)/);
        return found ? decodeURIComponent(found[1]) : '';
    }

    function api(method, op, body) {
        var headers = {};
        if (method !== 'GET') {
            headers['X-Splunk-Form-Key'] = formKey();
            headers['X-Requested-With'] = 'XMLHttpRequest';
        }
        return $.ajax({
            url: endpoint(op),
            type: method,
            contentType: 'application/json',
            dataType: 'json',
            headers: headers,
            data: body === undefined ? undefined : JSON.stringify(body)
        });
    }

    function failure(jqXHR) {
        var payload = jqXHR.responseJSON;
        if (payload && payload.errors && payload.errors.length) {
            return payload.errors;
        }
        if (jqXHR.status === 401 || jqXHR.status === 403) {
            return ['Not permitted (HTTP ' + jqXHR.status + '). Saving needs the ' +
                    'admin_all_objects capability.'];
        }
        if (jqXHR.status === 404) {
            return ['The setup endpoint is not registered (HTTP 404). ' +
                    'default/restmap.conf and default/web.conf are read at ' +
                    'startup only, so this needs a splunkd restart after the ' +
                    'app is installed or upgraded.'];
        }
        return ['HTTP ' + jqXHR.status + ': ' + (jqXHR.statusText || 'request failed')];
    }

    // ------------------------------------------------------------------
    // Small DOM helpers
    // ------------------------------------------------------------------

    function section(id, title, hint, collapsed) {
        var $s = $('<div class="sg-section"></div>').attr('data-section', id);
        if (collapsed) {
            $s.addClass('sg-collapsed');
        }
        var $title = $('<h4></h4>').text(title);
        if (hint) {
            $title.append($('<span class="sg-hint"></span>').text(hint));
        }
        var $head = $('<div class="sg-section-head"></div>').append($title);
        $head.on('click', function () { $s.toggleClass('sg-collapsed'); });
        return $s.append($head).append('<div class="sg-section-body"></div>');
    }

    function helpIcon(text) {
        if (!text) {
            return null;
        }
        var tipId = 'sg-help-' + (++uid);
        // role=img, not button: there is nothing to activate, focus alone
        // shows the tip, which the control also gets as its description.
        return $('<span class="sg-help" tabindex="0" role="img" aria-label="Help"></span>')
            .attr('aria-describedby', tipId)
            .append($('<span class="sg-help-icon" aria-hidden="true"></span>').text('?'))
            .append($('<span class="sg-help-text" role="tooltip"></span>')
                .attr('id', tipId).text(text));
    }

    // ------------------------------------------------------------------
    // Accessible names. The builders lay a field out as a .sg-field holding
    // a <label> and a control side by side, and a repeating row as a table
    // whose inputs sit under a column head. Neither ties the text to the
    // control, so a screen reader announces "edit text" with no name. This
    // pass links each label to its control (and its help text as the
    // description) and names each unlabelled control in a table cell after
    // its column head. It reruns whenever the builder adds rows or redraws.
    // ------------------------------------------------------------------

    var uid = 0;

    function linkField(el) {
        var $field = $(el);
        var $label = $field.children('label').first();
        var $control = $field.children('input, select, textarea').first();
        if (!$label.length || !$control.length || $label.attr('for')) {
            return;
        }
        var id = $control.attr('id') || ('sg-control-' + (++uid));
        $control.attr('id', id);
        $label.attr('for', id);
        // The help icon sits inside the label, so the label's own name would
        // end in "Help". Name the control from the label's text alone.
        var $help = $label.find('.sg-help');
        if ($help.length && !$control.attr('aria-label')) {
            var name = $.trim($label.clone().find('.sg-help').remove().end().text());
            if (name) {
                $control.attr('aria-label', name);
            }
        }
        var tipId = $label.find('.sg-help-text').attr('id');
        if (tipId && !$control.attr('aria-describedby')) {
            $control.attr('aria-describedby', tipId);
        }
    }

    function nameCellControl(el) {
        var $control = $(el);
        if ($control.attr('aria-label') || $control.attr('aria-labelledby')) {
            return;
        }
        var $cell = $control.closest('td');
        var $head = $control.closest('table').find('thead th').eq($cell.index());
        var name = $.trim($head.text());
        if (name) {
            $control.attr('aria-label', name);
        }
    }

    function accessibleNames($root) {
        var pending = false;
        function run() {
            pending = false;
            $root.find('.sg-field').each(function () { linkField(this); });
            $root.find('td input, td select, td textarea').each(function () {
                nameCellControl(this);
            });
        }
        run();
        // A label with for= hands every click inside it to its control, so
        // without this a click on the help icon would toggle a checkbox, or
        // move focus into the input and close the tip it was meant to open.
        $root.on('click', 'label .sg-help', function (e) {
            e.preventDefault();
        });
        if (window.MutationObserver) {
            new window.MutationObserver(function () {
                if (!pending) {
                    pending = true;
                    window.setTimeout(run, 0);
                }
            }).observe($root[0], {childList: true, subtree: true});
        }
    }

    function field(name, label, note, attrs) {
        var $input = $('<input type="text">').attr('data-field', name);
        if (attrs) {
            $input.attr(attrs);
        }
        var $label = $('<label></label>').text(label);
        var $help = helpIcon(note);
        if ($help) {
            $label.append($help);
        }
        return $('<div class="sg-field"></div>').append($label).append($input);
    }

    function val($root, name) {
        return $.trim($root.find('[data-field="' + name + '"]').val() || '');
    }

    function setVal($root, name, value) {
        $root.find('[data-field="' + name + '"]')
            .val(value === undefined || value === null ? '' : value);
    }

    function message($where, level, heading, lines) {
        var $msg = $('<div class="sg-msg"></div>').addClass('sg-msg-' + level)
            .append($('<div></div>').text(heading));
        if (lines && lines.length) {
            var $list = $('<ul></ul>');
            _.each(lines, function (line) {
                $list.append($('<li></li>').text(line));
            });
            $msg.append($list);
        }
        $where.empty().append($msg);
        return $msg;
    }

    // ------------------------------------------------------------------
    // Tabs
    // ------------------------------------------------------------------
    function tabs($root, defs, onShow) {
        var $strip = $('<div class="sg-tabs"></div>');
        var $panels = $('<div class="sg-tab-panels"></div>');
        var panelsById = {};
        var buttonsById = {};

        function show(id) {
            _.each(panelsById, function ($panel, key) {
                $panel.toggleClass('sg-tab-panel-active', key === id);
            });
            _.each(buttonsById, function ($btn, key) {
                $btn.toggleClass('sg-tab-active', key === id);
            });
            if (onShow) {
                onShow(id);
            }
        }

        _.each(defs, function (def) {
            var $btn = $('<button type="button" class="sg-tab"></button>').text(def.label);
            if (def.hint) {
                $btn.attr('title', def.hint);
            }
            $btn.on('click', function () { show(def.id); });
            buttonsById[def.id] = $btn;
            $strip.append($btn);

            var $panel = $('<div class="sg-tab-panel"></div>').attr('data-tab', def.id);
            panelsById[def.id] = $panel;
            $panels.append($panel);
        });

        $root.append($strip).append($panels);
        if (defs.length) {
            show(defs[0].id);
        }

        return {panels: panelsById, show: show};
    }

    // ------------------------------------------------------------------
    // Stepper
    // ------------------------------------------------------------------
    function stepper($root, defs) {
        var $head = $('<div class="sg-stepper"></div>');
        var $panels = $('<div class="sg-step-panels"></div>');
        var panelsById = {};
        var $stepEls = [];
        var $panelEls = [];
        var currentIndex = 0;

        function goTo(i) {
            if (i < 0 || i >= defs.length || $stepEls[i].hasClass('sg-step-disabled')) {
                return;
            }
            currentIndex = i;
            _.each($stepEls, function ($el, idx) {
                $el.toggleClass('sg-step-active', idx === i);
            });
            _.each($panelEls, function ($el, idx) {
                $el.toggleClass('sg-step-panel-active', idx === i);
            });
        }

        function enable(i) {
            if ($stepEls[i]) {
                $stepEls[i].removeClass('sg-step-disabled');
            }
        }

        function current() {
            return currentIndex;
        }

        _.each(defs, function (def, i) {
            var $step = $('<div class="sg-step"></div>').attr('data-step', def.id)
                .append($('<span class="sg-step-n"></span>').text(i + 1))
                .append($('<span class="sg-step-label"></span>').text(def.label));
            if (i > 0) {
                $step.addClass('sg-step-disabled');
            }
            $step.on('click', function () { goTo(i); });
            $stepEls.push($step);
            $head.append($step);

            var $panel = $('<div class="sg-step-panel"></div>').attr('data-step', def.id);
            panelsById[def.id] = $panel;
            $panelEls.push($panel);
            $panels.append($panel);
        });

        $root.append($head).append($panels);
        goTo(0);

        return {panels: panelsById, goTo: goTo, enable: enable, current: current};
    }

    return {
        endpoint: endpoint,
        formKey: formKey,
        api: api,
        failure: failure,
        section: section,
        field: field,
        helpIcon: helpIcon,
        accessibleNames: accessibleNames,
        val: val,
        setVal: setVal,
        message: message,
        tabs: tabs,
        stepper: stepper
    };
});
