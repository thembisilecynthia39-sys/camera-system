#version 430 core
/*
Copyright 2024 Panasonic Advanced Technology Development Co.,Ltd. (Liu Yang)
Distributed under MIT license. See LICENSE for more information.
*/

//draw 2d gaussian using proprocess data.


#define OFFSET_PREP_U 0
#define OFFSET_PREP_COVINV 3
#define OFFSET_PREP_COLOR 6
#define OFFSET_PREP_AXIS1 9
#define OFFSET_PREP_AXIS2 11
#define OFFSET_PREP_ALPHA 13
#define DIM_PREP 14

layout(location = 0) in vec2 vert;


layout (std430, binding=0) buffer GaussianData {
	float gs_data[];
};
layout (std430, binding=1) buffer GaussianOrder {
	int gs_index[];
};
layout (std430, binding=3) buffer GaussianPrep {
	float gs_prep[];
};

uniform vec2 win_size;

out vec3 color;
out float alpha;
out vec3 cinv2d;
out vec2 d_pix;  // local coordinate in quad, unit in pixel

vec3 get_prep_vec3(int offset)
{
	return vec3(gs_prep[offset], gs_prep[offset + 1], gs_prep[offset + 2]);
}

vec2 get_prep_vec2(int offset)
{
	return vec2(gs_prep[offset], gs_prep[offset + 1]);
}

float get_prep_vec1(int offset)
{
	return float(gs_prep[offset]);
}

void main()
{
	int gs_id = gs_index[gl_InstanceID];
	int base_prep = gs_id * DIM_PREP;
	gl_Position = vec4(-100);

	vec3 u = get_prep_vec3(base_prep + OFFSET_PREP_U);

	if (u == vec3(-100))
	{
		return;
	}

	vec2 axis1 = get_prep_vec2(base_prep + OFFSET_PREP_AXIS1);
	vec2 axis2 = get_prep_vec2(base_prep + OFFSET_PREP_AXIS2);
	vec2 d_pixel = axis1 * vert.x + axis2 * vert.y;
	vec2 pix = u.xy + d_pixel / win_size * 2.0;  // pixel offset to NDC
	gl_Position = vec4(pix, u.z , 1.0f);
    
	//color = computeColor(sh_offset, ray_dir);
	color = get_prep_vec3(base_prep + OFFSET_PREP_COLOR);
	alpha = get_prep_vec1(base_prep + OFFSET_PREP_ALPHA);
	cinv2d = get_prep_vec3(base_prep + OFFSET_PREP_COVINV);
	d_pix = d_pixel;

}
