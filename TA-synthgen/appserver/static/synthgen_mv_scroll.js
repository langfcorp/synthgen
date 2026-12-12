/*
 * synthgen_mv_scroll.js -- puts a scrollbar inside individual table cells.
 *
 * A dashboard that wants it sets a token to a JSON object mapping
 * table id -> the columns to scroll, and loads this script:
 *
 *     <dashboard script="synthgen_mv_scroll.js">
 *       <init>
 *         <set token="sg_mv_scroll">{"my_table": ["my_field", "my_other_field"]}</set>
 *       </init>
 *       ...
 *       <table id="my_table"> ... </table>
 *
 * Example JSON formats are: 
 *   - {"my_table": "my_field"}
 *   - {"my_table": ["my_field"]}
 *   - {"my_table": ["my_field", "my_other_field"]}
 *   - {"my_table":    {"fields": ["my_field"], "maxHeight": "14em"},
 *      "other_table": {"fields": "*", "maxHeight": "8em", "maxWidth": "420px"}}
 *
 */
require([
    'underscore',
    'jquery',
    'splunkjs/mvc',
    'splunkjs/mvc/tableview',
    'splunkjs/mvc/simplexml/ready!'
], function (_, $, mvc, TableView) {
    'use strict';

    var TOKEN = 'sg_mv_scroll';
    var DEFAULT_MAX_HEIGHT = '10em';

    var installed = {};

    var ScrollCellRenderer = TableView.BaseCellRenderer.extend({
        initialize: function (options) {
            this.fields = options.fields;          // array, or the string '*'
            this.maxHeight = options.maxHeight;
            this.maxWidth = options.maxWidth;
        },

        canRender: function (cell) {
            return this.fields === '*' || _.contains(this.fields, cell.field);
        },

        render: function ($td, cell) {
            var values = _.isArray(cell.value) ? cell.value : [cell.value];
            var $box = $('<div class="sg-mv-scroll"></div>').css('max-height', this.maxHeight);

            _.each(values, function (value) {
                $box.append($('<div class="sg-mv-scroll-item"></div>').text(
                    value === null || value === undefined ? '' : value));
            });

            $td.addClass('sg-mv-scroll-cell').empty().append($box);
            if (this.maxWidth) {
                $td.css('max-width', this.maxWidth);
            }
        }
    });

    function normalise(spec) {
        var conf = _.isString(spec) || _.isArray(spec) ? { fields: spec } : (spec || {});
        var fields = conf.fields;

        if (fields !== '*' && !_.isArray(fields)) {
            fields = _.isString(fields) ? [fields] : null;
        }
        if (_.isArray(fields)) {
            fields = _.filter(fields, function (name) {
                return _.isString(name) && name.length > 0;
            });
        }
        if (!fields || (_.isArray(fields) && !fields.length)) {
            return null;
        }
        return {
            fields: fields,
            maxHeight: conf.maxHeight || DEFAULT_MAX_HEIGHT,
            maxWidth: conf.maxWidth || null
        };
    }

    function apply(config) {
        _.each(_.keys(installed), function (id) {
            if (!_.has(config, id)) {
                remove(id);
            }
        });

        _.each(config, function (spec, id) {
            var conf = normalise(spec);
            if (!conf) {
                console.warn('synthgen_mv_scroll: no fields configured for table "' + id + '"');
                return;
            }

            var component = mvc.Components.get(id);
            if (!component) {
                console.warn('synthgen_mv_scroll: no table with id "' + id + '" on this dashboard');
                return;
            }

            component.getVisualization(function (tableView) {
                remove(id);
                var renderer = new ScrollCellRenderer(conf);
                tableView.addCellRenderer(renderer);
                installed[id] = { view: tableView, renderer: renderer };
                tableView.table.render();
            });
        });
    }

    function remove(id) {
        var entry = installed[id];
        if (!entry) {
            return;
        }
        entry.view.removeCellRenderer(entry.renderer);
        entry.view.table.render();
        delete installed[id];
    }

    function readToken() {
        var models = [mvc.Components.get('submitted'), mvc.Components.get('default')];
        var raw = null;

        // submitted wins where a form has one
        for (var i = 0; i < models.length; i++) {
            if (models[i] && models[i].get(TOKEN) != null) {
                raw = models[i].get(TOKEN);
                break;
            }
        }
        if (raw === null || raw === '') {
            return {};
        }
        if (_.isObject(raw)) {
            return raw;
        }
        try {
            return JSON.parse(raw);
        } catch (e) {
            console.warn('synthgen_mv_scroll: $' + TOKEN + '$ is not valid JSON, ignoring: ' + raw);
            return {};
        }
    }

    _.each(['default', 'submitted'], function (name) {
        var model = mvc.Components.get(name);
        if (model) {
            model.on('change:' + TOKEN, function () {
                apply(readToken());
            });
        }
    });

    apply(readToken());
});
