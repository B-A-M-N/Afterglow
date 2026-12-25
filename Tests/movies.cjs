// RETIRED — kept as a record, not as a check.
//
// This harness translated the provider panel methods out of AfterglowView.cs
// into JavaScript and ran synthetic replies against them. Those methods were
// removed from the shipped view, and the movie tools moved to
// Dev/UnityEditor, so there is no production code left to translate. Left
// unmarked it failed with ENOENT on a file that no longer exists, which is a
// confusing way to say the subject is gone.
//
// What it asserts now is the removal itself: the shipped view must not carry a
// provider panel or a third-party directory, and the dev-only tool must stay
// out of the shipped sources.
'use strict';
const {readFileSync} = require('node:fs');
const assert = require('node:assert/strict');

const read = p => readFileSync(__dirname + '/../World/Assets/Afterglow/' + p, 'utf8');
const view = read('AfterglowView.cs');

assert(!view.includes('MovieLimit'),
       'the shipped view must not carry a provider panel');
assert(!view.includes('Optional provider panels'),
       'the provider panel section is gone from the shipped view');
assert(!/iptv/i.test(view),
       'the shipped view must not reference a third-party directory');

const editor = readFileSync(
    __dirname + '/../Dev/UnityEditor/AfterglowMovieTools.cs', 'utf8');
assert(editor.includes('new VRCUrl[50]'),
       'the dev-only movie tool still allocates its list');

console.log('RETIRED  provider panel harness. The shipped view carries no provider panel; the dev-only movie tool is intact.');

// refresh-lab.cjs reads this. There is no model to export any more, and a lab
// page regenerated from nothing would be worse than no regeneration.
module.exports = {code: ''};
