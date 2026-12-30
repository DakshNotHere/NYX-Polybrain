# Third-party notices

Original NYX Polybrain source code is licensed under the [GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE). The third-party components below remain under their respective licenses, which permit redistribution and use alongside AGPL-3.0 when their notices and attribution requirements are preserved.

## Brain contour data

The coordinate arrays in [UI by User/js/brain-contour.js](UI%20by%20User/js/brain-contour.js) are derived from:

- **Source work:** [Human brain, Cerebrum & Brainstem](https://sketchfab.com/3d-models/human-brain-cerebrum-brainstem-0aa0e33c5c854d1bab7bac9e1c7acaec)
- **Author:** [FrankJohansson (@pranktoy)](https://sketchfab.com/pranktoy)
- **License:** [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/)
- **Changes made:** Only sparse outer surface anchor coordinates (`2,817` voxel-sampled points) and `28` anatomical contour loops (`745` points) were extracted and transformed for constellation rendering. No original mesh topology, faces, normals, UVs, textures, or `.dae`/`.zip` archive are included in this repository.
- This attribution does not imply endorsement by the original author.

## Three.js

[Bundled library](UI%20by%20User/vendor/three.min.js) under the MIT License (retained verbatim below; compatible with AGPL-3.0):

Copyright 2010-2021 Three.js Authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
