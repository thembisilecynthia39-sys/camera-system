#version 430 core

layout(location = 0) in vec2 vert;

layout(std430, binding = 0) buffer GaussianData {
    float gs_data[];
};
layout(std430, binding = 1) buffer GaussianOrder {
    uint gs_index[];
};
layout(std430, binding = 4) buffer PreviewOrder {
    uint preview_index[];
};

uniform mat4 view_matrix;
uniform mat4 projection_matrix;
uniform vec3 camera_position;
uniform int data_sh_dim;
uniform int render_sh_dim;
uniform int gs_num;
uniform int preview_mode;
uniform float sphere_sigma_multiplier;

out vec2 local_quad;
flat out vec3 sphere_center;
flat out float sphere_radius;
flat out vec3 gaussian_color;
flat out float gaussian_alpha;

const int OFFSET_DATA_POS = 0;
const int OFFSET_DATA_SCALE = 7;
const int OFFSET_DATA_ALPHA = 10;
const int OFFSET_DATA_SH = 11;
const float SH_C0_0 = 0.28209479177387814;

vec3 get_vec3(int offset)
{
    return vec3(gs_data[offset], gs_data[offset + 1], gs_data[offset + 2]);
}

// Match the real SH basis and RGB coefficient order of gau_prep.glsl.
vec3 compute_color(int offset, vec3 direction)
{
    vec3 color = SH_C0_0 * get_vec3(offset);
    if (render_sh_dim > 3)
    {
        float x = direction.x, y = direction.y, z = direction.z;
        color += -0.4886025119029199 * y * get_vec3(offset + 3)
                 + 0.4886025119029199 * z * get_vec3(offset + 6)
                 - 0.4886025119029199 * x * get_vec3(offset + 9);
        if (render_sh_dim > 12)
        {
            float xx = x * x, yy = y * y, zz = z * z;
            float xy = x * y, yz = y * z, xz = x * z;
            color += 1.0925484305920792 * xy * get_vec3(offset + 12)
                     - 1.0925484305920792 * yz * get_vec3(offset + 15)
                     + 0.31539156525252005 * (2.0 * zz - xx - yy) * get_vec3(offset + 18)
                     - 1.0925484305920792 * xz * get_vec3(offset + 21)
                     + 0.5462742152960396 * (xx - yy) * get_vec3(offset + 24);
            if (render_sh_dim > 27)
            {
                color += -0.5900435899266435 * y * (3.0 * xx - yy) * get_vec3(offset + 27)
                         + 2.890611442640554 * xy * z * get_vec3(offset + 30)
                         - 0.4570457994644658 * y * (4.0 * zz - xx - yy) * get_vec3(offset + 33)
                         + 0.3731763325901154 * z * (2.0 * zz - 3.0 * xx - 3.0 * yy) * get_vec3(offset + 36)
                         - 0.4570457994644658 * x * (4.0 * zz - xx - yy) * get_vec3(offset + 39)
                         + 1.445305721320277 * z * (xx - yy) * get_vec3(offset + 42)
                         - 0.5900435899266435 * x * (xx - 3.0 * yy) * get_vec3(offset + 45);
            }
        }
    }
    return max(vec3(0.0), vec3(0.5) + color);
}

void main()
{
    int instance_id = gl_InstanceID;
    int gs_id = preview_mode != 0 ? int(preview_index[instance_id]) : int(gs_index[instance_id]);
    int dim_gs = 3 + 4 + 3 + 1 + data_sh_dim;
    int base_gs = gs_id * dim_gs;
    vec3 world_center = get_vec3(base_gs + OFFSET_DATA_POS);
    vec3 scale = get_vec3(base_gs + OFFSET_DATA_SCALE);
    float radius = max(max(scale.x, scale.y), scale.z) * sphere_sigma_multiplier;
    vec4 view_position = view_matrix * vec4(world_center, 1.0);
    vec4 clip_position = projection_matrix * view_position;
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    if (gs_id < 0 || gs_id >= gs_num || view_position.z >= -0.0001 || clip_position.w <= 0.0)
        return;

    float camera_depth = max(-view_position.z, 0.0001);
    vec2 radius_ndc = abs(vec2(
        projection_matrix[0][0] * radius / camera_depth,
        projection_matrix[1][1] * radius / camera_depth
    ));
    vec2 center_ndc = clip_position.xy / clip_position.w;
    gl_Position = vec4(center_ndc + vert * radius_ndc, clip_position.z / clip_position.w, 1.0);
    local_quad = vert;
    sphere_center = view_position.xyz;
    sphere_radius = max(radius, 0.000001);
    gaussian_color = compute_color(
        base_gs + OFFSET_DATA_SH, normalize(world_center - camera_position)
    );
    gaussian_alpha = clamp(gs_data[base_gs + OFFSET_DATA_ALPHA], 0.0, 1.0);
}
