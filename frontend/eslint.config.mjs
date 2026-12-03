import js from '@eslint/js';
import parser from '@typescript-eslint/parser';

export default [
  {
    files: ['src/**/*.mjs'],
    ...js.configs.recommended,
    languageOptions: { globals: { TextDecoderStream: 'readonly' } },
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    languageOptions: { parser, parserOptions: { ecmaFeatures: { jsx: true } } },
    rules: {
      'no-debugger': 'error',
      'no-duplicate-imports': 'error',
      'no-unreachable': 'error',
      'eqeqeq': ['error', 'always', { null: 'ignore' }],
    },
  },
];
