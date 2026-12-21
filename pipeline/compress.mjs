// Draco-compress every tile in place and refresh bytes/sha256 in <lod>.json.
// usage: node pipeline/compress.mjs out/
// Blender's pip wheel has no Draco library, so compression happens here instead.
import { NodeIO, PropertyType } from '@gltf-transform/core';
import { KHRDracoMeshCompression, ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { dedup, weld, draco } from '@gltf-transform/functions';
import draco3d from 'draco3dgltf';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { join } from 'node:path';

const dir = process.argv[2];
const io = new NodeIO()
  .registerExtensions(ALL_EXTENSIONS)
  .registerDependencies({ 'draco3d.encoder': await draco3d.createEncoderModule(), 'draco3d.decoder': await draco3d.createDecoderModule() });

for (const lod of ['island', 'area', 'street']) {
  const meta = join(dir, `${lod}.json`);
  if (!existsSync(meta)) continue;
  const m = JSON.parse(readFileSync(meta, 'utf8'));
  let before = 0, after = 0;
  for (const t of m.tiles) {
    const path = join(dir, 'tiles', t.file);
    const doc = await io.read(path);
    // 16-bit positions: about 1 cm steps on a street tile, 25 cm on a 16 km island tile.
    // Never dedup materials: their names are the contract with the app (wall_*, roof...), and
    // they look identical here because colour comes from the vertices.
    await doc.transform(dedup({ propertyTypes: [PropertyType.ACCESSOR, PropertyType.MESH, PropertyType.TEXTURE] }), weld(), draco({ method: 'edgebreaker', quantizePosition: 16, quantizeColor: 8 }));
    const bytes = await io.writeBinary(doc);
    writeFileSync(path, bytes);
    before += t.bytes; after += bytes.length;
    t.bytes = bytes.length;
    t.sha256 = createHash('sha256').update(bytes).digest('hex');
  }
  writeFileSync(meta, JSON.stringify(m));
  console.log(`${lod}: ${(before / 1e6).toFixed(1)} MB -> ${(after / 1e6).toFixed(1)} MB`);
}
