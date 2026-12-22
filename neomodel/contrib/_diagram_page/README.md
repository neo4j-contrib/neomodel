# HTML page of `neomodel_generate_diagram`

`neomodel.contrib.diagram.to_html()` puts these files into one HTML file.

- `index.html`: markup and styles, with a placeholder for each part.
- `layout.js`: turns diagram data into an SVG. It has no state and also runs in
  Node.js, which is handy for checking layouts.
- `app.js`: tabs, selection, search, side panel, zoom.
- `elk.bundled.js`: elkjs 0.9.3, unmodified, from
  <https://registry.npmjs.org/elkjs/-/elkjs-0.9.3.tgz> (`lib/elk.bundled.js`).

elkjs is not covered by neomodel's MIT licence. It is distributed under the
Eclipse Public License 2.0, see `elk.LICENSE.md`. Its source code is at
<https://github.com/kieler/elkjs/tree/0.9.3>.
