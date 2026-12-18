import {z} from 'zod';

export type GeneralSettings = {enable_images?: boolean};

export const generalSettingsSchema = z.object({enable_images: z.boolean()});
