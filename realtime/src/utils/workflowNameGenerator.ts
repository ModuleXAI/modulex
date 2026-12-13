import {
  uniqueNamesGenerator,
  adjectives,
  NumberDictionary,
  type Config,
} from 'unique-names-generator';

const workflowNouns = [
  'pipeline', 'stream', 'circuit', 'nexus', 'pulse',
  'matrix', 'forge', 'relay', 'beacon', 'vertex',
  'prism', 'orbit', 'spark', 'flux', 'cascade',
  'engine', 'vector', 'signal', 'bridge', 'core',
];

const numberDictionary = NumberDictionary.generate({ min: 100, max: 999 });

const config: Config = {
  dictionaries: [adjectives, workflowNouns, numberDictionary],
  separator: '-',
  length: 3,
  style: 'lowerCase',
};

/**
 * Generate a unique workflow name
 * Example: "elegant-circuit-847"
 */
export function generateWorkflowName(): string {
  return uniqueNamesGenerator(config);
}

/**
 * Generate default workflow schema
 */
export function generateDefaultWorkflowSchema(
  name: string,
  authorEmail: string,
  description = '',
  tags: string[] = []
): Record<string, unknown> {
  return {
    workflow: {
      metadata: {
        name,
        description,
        version: '1.0.0',
        tags,
        author: authorEmail,
      },
      state_schema: {
        fields: {},
      },
      nodes: [],
      edges: [],
      entry_point: '__start__',
    },
    input: {},
    config: {
      thread_id: null,
    },
    stream: true,
  };
}
