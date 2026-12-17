import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import Ajv2020 from 'ajv/dist/2020.js';
import addFormats from 'ajv-formats';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const contractsDir = path.resolve(__dirname, '..');
const openapiPath = path.join(contractsDir, 'Niyojan.openapi.json');
const fixturesDir = path.join(contractsDir, 'fixtures');

const openapi = JSON.parse(fs.readFileSync(openapiPath, 'utf8'));
const schemas = openapi.components?.schemas ?? {};

const ajv = new Ajv2020({ allErrors: true, strict: false });
addFormats(ajv);

// Register the full OpenAPI document so $ref: "#/components/schemas/..." resolves natively
ajv.addSchema(openapi, 'openapi.json');

const PREFIX_TO_SCHEMA = [
  ['create-', 'Create'],
  ['created', 'Created'],
  ['edit', 'Edit'],
  ['version', 'Version'],
  ['action', 'Action'],
  ['proposal', 'Proposal'],
  ['snapshot', 'Snapshot'],
  ['receipt', 'Receipt'],
  ['events', 'Events'],
  ['error', 'Error'],
];

function resolveSchemaName(filename) {
  for (const [prefix, schemaName] of PREFIX_TO_SCHEMA) {
    if (filename.startsWith(prefix)) {
      return schemaName;
    }
  }
  throw new Error(`Cannot map fixture filename "${filename}" to an OpenAPI schema`);
}

let passed = 0;
let failed = 0;

for (const kind of ['valid', 'invalid']) {
  const dir = path.join(fixturesDir, kind);
  if (!fs.existsSync(dir)) {
    console.error(`Missing fixtures directory: ${dir}`);
    process.exit(1);
  }

  const files = fs.readdirSync(dir).filter((f) => f.endsWith('.json')).sort();
  if (files.length === 0) {
    console.error(`No fixture files found in ${dir}`);
    process.exit(1);
  }

  for (const file of files) {
    const schemaName = resolveSchemaName(file);
    if (!schemas[schemaName]) {
      console.error(`Schema "${schemaName}" not found in Niyojan.openapi.json`);
      process.exit(1);
    }

    const validate = ajv.getSchema(`openapi.json#/components/schemas/${schemaName}`);
    const data = JSON.parse(fs.readFileSync(path.join(dir, file), 'utf8'));
    const isValid = validate(data);

    if (kind === 'valid' && isValid) {
      passed++;
    } else if (kind === 'invalid' && !isValid) {
      passed++;
    } else {
      failed++;
      console.error(
        `FAIL [${kind}/${file}] against ${schemaName}: expected ${kind === 'valid' ? 'VALID' : 'INVALID'}, got ${isValid ? 'VALID' : 'INVALID'}`
      );
      if (validate.errors) {
        console.error(JSON.stringify(validate.errors, null, 2));
      }
    }
  }
}

console.log(`Fixture validation complete: ${passed} passed, ${failed} failed.`);
if (failed > 0) {
  process.exit(1);
}
